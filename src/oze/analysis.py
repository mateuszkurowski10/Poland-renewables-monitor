"""Obliczenia: przygotowanie danych, okresy, wskaźniki, korelacje, regresje, diagnostyka, CF, emisje, sezonowość."""
import warnings

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from statsmodels.stats.diagnostic import acorr_breusch_godfrey, acorr_ljungbox, het_breuschpagan
from statsmodels.stats.outliers_influence import variance_inflation_factor

from .config import EMISJE, KATEGORIE_ALL, KATEGORIE_OZE, NIE_GENERACJA, TZ_LOCAL, kategoria

DNI = ["pon.", "wt.", "śr.", "czw.", "pt.", "sob.", "niedz."]
MIESIACE = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"]


def pl(x, dec=1, sign=False):
    """Liczba w formacie polskim (przecinek, znak minus); wartości zaokrąglone do zera nie dostają znaku."""
    if x is None or (isinstance(x, (float, np.floating)) and np.isnan(x)):
        return "brak danych"
    x = float(x)
    if round(x, dec) == 0:
        x = 0.0
    s = f"{x:+.{dec}f}" if (sign and x != 0) else f"{x:.{dec}f}"
    return s.replace(".", ",").replace("-", "−")


# ---------------------------------------------------------------- przygotowanie danych
def prepare(raw):
    """Dodaje kolumny pochodne do archiwum godzinowego (indeks UTC). Wiersze z <60% serii produkcji uznajemy za niekompletne."""
    d = raw.copy()
    gen = [c for c in d.columns if c not in NIE_GENERACJA]
    d[gen] = d[gen].apply(pd.to_numeric, errors="coerce")
    for c in ["Load", "price_eur_mwh", "wind_slupsk_kmh", "wind_mean_kmh", "solar_mean_wm2", "temp_mean_c"]:
        d[c] = pd.to_numeric(d[c], errors="coerce") if c in d else np.nan
    valid = (d[gen].notna().mean(axis=1) >= 0.6) if gen else pd.Series(False, index=d.index)
    for kat in KATEGORIE_ALL:
        cols = [c for c in gen if kategoria(c) == kat]
        d["MW_" + kat] = (d[cols].sum(axis=1) if cols else 0.0)
        d.loc[~valid, "MW_" + kat] = np.nan
    mw = ["MW_" + k for k in KATEGORIE_ALL]
    d["Total_Gen_MW"] = d[mw].sum(axis=1, min_count=1)
    d["OZE_MW"] = d[["MW_" + k for k in KATEGORIE_OZE]].sum(axis=1, min_count=1)
    d["OZE_Share_Pct"] = d["OZE_MW"] / d["Total_Gen_MW"] * 100
    d["Wind_MW"], d["Solar_MW"] = d["MW_Wiatr"], d["MW_Fotowoltaika"]
    d["RES_MW"] = d["Wind_MW"] + d["Solar_MW"]
    d["PV_Share_Pct"] = d["Solar_MW"] / d["Total_Gen_MW"] * 100
    d["Wind_Share_Pct"] = d["Wind_MW"] / d["Total_Gen_MW"] * 100
    d["Coal_Share_Pct"] = d["MW_Węgiel"] / d["Total_Gen_MW"] * 100
    d["Fossil_MW"] = d["MW_Węgiel"] + d["MW_Gaz"]
    d["Load_GW"] = d["Load"] / 1000
    d["Total_GW"] = d["Total_Gen_MW"] / 1000
    d["Residual_Load_GW"] = d["Load_GW"] - d["RES_MW"] / 1000
    em = [c for c in EMISJE if c in gen]
    if em:
        em_mw = d[em].sum(axis=1, min_count=1)
        d["EM_MW"] = em_mw.where(valid)
        d["CO2_g_kwh"] = (sum(d[c].fillna(0) * EMISJE[c] for c in em) / em_mw).where(valid & (em_mw > 0))
    else:
        d["EM_MW"], d["CO2_g_kwh"] = np.nan, np.nan
    loc = d.index.tz_convert(TZ_LOCAL)
    d["timestamp_pl"] = loc
    d["hour"], d["dow"], d["month"] = loc.hour, loc.dayofweek, loc.month
    return d


def last_hour(d):
    """Ostatnia godzina z kompletnymi danymi o produkcji."""
    ok = d.index[d["OZE_Share_Pct"].notna()]
    return ok.max() if len(ok) else None


def window(d, end, days, offset=0):
    """Okno (end - (offset+1)*days*24h, end - offset*days*24h]: dokładnie days*24 godzin."""
    hi = end - pd.Timedelta(hours=24 * days * offset)
    lo = hi - pd.Timedelta(hours=24 * days)
    return d[(d.index > lo) & (d.index <= hi)]


def coverage(w, days, cols=("OZE_Share_Pct", "price_eur_mwh")):
    """Odsetek godzin z danymi w oknie (wg najgorszej z kolumn)."""
    n = days * 24
    return min(w[c].notna().sum() for c in cols) / n if n else 0.0


def wmean_share(w, num="OZE_MW", den="Total_Gen_MW"):
    ok = w[[num, den]].dropna()
    return ok[num].sum() / ok[den].sum() * 100 if len(ok) and ok[den].sum() else np.nan


def kpis(w):
    em = w[["CO2_g_kwh", "EM_MW"]].dropna()
    return {
        "avg_oze": wmean_share(w), "max_oze": w["OZE_Share_Pct"].max(),
        "avg_price": w["price_eur_mwh"].mean(), "min_price": w["price_eur_mwh"].min(),
        "co2": (em["CO2_g_kwh"] * em["EM_MW"]).sum() / em["EM_MW"].sum() if len(em) and em["EM_MW"].sum() else np.nan,
        "avg_load": w["Load_GW"].mean(),
    }


def mix_shares(w):
    """Udział kategorii w produkcji [%] (ważony energią)."""
    tot = w["Total_Gen_MW"].sum()
    return {k: (w["MW_" + k].sum() / tot * 100 if tot else np.nan) for k in KATEGORIE_ALL}


# ---------------------------------------------------------------- wnioski
def _kier(delta, eps):
    return "bez istotnej zmiany" if abs(delta) < eps else ("wzrost" if delta > 0 else "spadek")


def siła(r):
    a = abs(r)
    return ("bardzo słaba" if a < 0.2 else "słaba" if a < 0.4 else "umiarkowana" if a < 0.6
            else "silna" if a < 0.8 else "bardzo silna")


def insights(cur, prev, k_cur, k_prev, label_gen="", label_loc=""):
    """3-4 wnioski generowane z danych: wskaźnik, kierunek, wartość i krótka interpretacja.

    label_gen: okres porównawczy w dopełniaczu ("poprzedniego okresu (7 dni)"), label_loc: w miejscowniku ("poprzednim okresie (7 dni)").
    """
    out = []
    # 1. udział OZE
    if prev is not None and not np.isnan(k_prev["avg_oze"]):
        dlt = k_cur["avg_oze"] - k_prev["avg_oze"]
        kier = _kier(dlt, 0.5)
        if kier.startswith("bez"):
            tekst = (f"Średni udział OZE wyniósł **{pl(k_cur['avg_oze'])}%** i nie zmienił się istotnie względem {label_gen} "
                     f"({pl(k_prev['avg_oze'])}%, różnica {pl(dlt, 1, True)} pkt proc.).")
        else:
            tekst = (f"Średni udział OZE w produkcji wyniósł **{pl(k_cur['avg_oze'])}%**, co oznacza {kier} o **{pl(abs(dlt))} pkt proc.** "
                     f"względem {label_gen} ({pl(k_prev['avg_oze'])}%).")
        out.append({"wskaznik": "Udział OZE", "kierunek": kier, "ocena": "neutral" if kier.startswith("bez") else ("good" if dlt > 0 else "bad"), "tekst": tekst})
    else:
        out.append({"wskaznik": "Udział OZE", "kierunek": "brak porównania", "ocena": "neutral",
                    "tekst": f"Średni udział OZE w produkcji wyniósł **{pl(k_cur['avg_oze'])}%**. Brak kompletnych danych z okresu porównawczego."})
    # 2. cena
    if prev is not None and not np.isnan(k_prev["avg_price"]) and k_prev["avg_price"]:
        dlt = k_cur["avg_price"] - k_prev["avg_price"]
        proc = dlt / abs(k_prev["avg_price"]) * 100
        kier = _kier(proc, 3)
        if kier.startswith("bez"):
            tekst = (f"Średnia cena RDN wyniosła **{pl(k_cur['avg_price'], 0)} EUR/MWh** i nie różni się istotnie od {label_gen} "
                     f"({pl(proc, 1, True)}%).")
        else:
            tekst = (f"Średnia cena RDN wyniosła **{pl(k_cur['avg_price'], 0)} EUR/MWh**, czyli {'więcej' if dlt > 0 else 'mniej'} o "
                     f"**{pl(abs(dlt), 0)} EUR/MWh ({pl(abs(proc), 0)}%)** niż w {label_loc}.")
        out.append({"wskaznik": "Cena RDN", "kierunek": kier, "ocena": "neutral" if kier.startswith("bez") else ("bad" if dlt > 0 else "good"), "tekst": tekst})
    else:
        out.append({"wskaznik": "Cena RDN", "kierunek": "brak porównania", "ocena": "neutral",
                    "tekst": f"Średnia cena RDN wyniosła **{pl(k_cur['avg_price'], 0)} EUR/MWh**. Brak kompletnych danych z okresu porównawczego."})
    # 3. zależność OZE-cena
    ok = cur[["OZE_Share_Pct", "price_eur_mwh"]].dropna()
    if len(ok) >= 24:
        rp, rs = ok.corr().iloc[0, 1], ok.corr(method="spearman").iloc[0, 1]
        out.append({"wskaznik": "Zależność OZE–cena", "kierunek": "ujemna" if rp < 0 else "dodatnia", "ocena": "neutral",
                    "tekst": f"Korelacja udziału OZE z ceną jest **{siła(rp)} {'ujemna' if rp < 0 else 'dodatnia'}** "
                             f"(Pearson {pl(rp, 2)}, Spearman {pl(rs, 2)}). To zależność statystyczna, nie dowód przyczynowości: "
                             f"na cenę wpływają też popyt, import i dostępność elektrowni."})
    # 4. miks
    if prev is not None:
        m_c, m_p = mix_shares(cur), mix_shares(prev)
        zm = {k: m_c[k] - m_p[k] for k in KATEGORIE_ALL if not (np.isnan(m_c[k]) or np.isnan(m_p[k]))}
        if zm:
            k = max(zm, key=lambda x: abs(zm[x]))
            kier = _kier(zm[k], 0.5)
            out.append({"wskaznik": "Miks energetyczny", "kierunek": kier, "ocena": "neutral",
                        "tekst": (f"Największa zmiana w miksie dotyczy kategorii **{k.lower()}**: jej udział {'wzrósł' if zm[k] > 0 else 'spadł'} "
                                  f"z {pl(m_p[k])}% do **{pl(m_c[k])}%** ({pl(zm[k], 1, True)} pkt proc.)." if not kier.startswith("bez")
                                  else "Struktura miksu nie zmieniła się istotnie (żadna kategoria nie zmieniła udziału o 0,5 pkt proc. lub więcej).")})
    return out


# ---------------------------------------------------------------- korelacje
ZMIENNE_KORELACJI = {
    "Udział OZE [%]": "OZE_Share_Pct", "Udział fotowoltaiki [%]": "PV_Share_Pct", "Udział wiatru [%]": "Wind_Share_Pct",
    "Zapotrzebowanie [GW]": "Load_GW", "Produkcja ogółem [GW]": "Total_GW", "Cena RDN [EUR/MWh]": "price_eur_mwh",
}


def correlations(w):
    cols = {k: v for k, v in ZMIENNE_KORELACJI.items() if v in w and w[v].notna().sum() > 2}
    x = w[list(cols.values())].dropna()
    x.columns = list(cols.keys())
    if len(x) < 24:
        return None
    return {"pearson": x.corr(), "spearman": x.corr(method="spearman"), "n": len(x)}


def corr_table_with_price(c):
    cena = "Cena RDN [EUR/MWh]"
    rows = []
    for k in c["pearson"].columns:
        if k == cena:
            continue
        rp, rs = c["pearson"].loc[k, cena], c["spearman"].loc[k, cena]
        rows.append({"Zmienna": k, "Pearson": rp, "Spearman": rs,
                     "Siła i kierunek": f"{siła(rp)} {'ujemna' if rp < 0 else 'dodatnia'}"})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- regresje OLS
ETYKIETY = {"Intercept": "Stała [EUR/MWh]", "OZE_Share_Pct": "Udział OZE [EUR/MWh na 1 pkt proc.]",
            "Load_GW": "Zapotrzebowanie [EUR/MWh na 1 GW]"}
MODELE = {"M1: udział OZE": "price_eur_mwh ~ OZE_Share_Pct", "M2: zapotrzebowanie": "price_eur_mwh ~ Load_GW",
          "M3: udział OZE + zapotrzebowanie": "price_eur_mwh ~ OZE_Share_Pct + Load_GW"}


def fit_models(w, hac=True, maxlags=24):
    """Trzy modele OLS ceny godzinowej. Przy hac=True błędy standardowe są odporne na autokorelację i heteroskedastyczność."""
    out = {}
    for nazwa, f in MODELE.items():
        zm = [v for v in ["OZE_Share_Pct", "Load_GW"] if v in f]
        x = w[["price_eur_mwh"] + zm].dropna()
        if len(x) < 48:
            continue
        ml = max(1, min(maxlags, len(x) // 10))
        res = smf.ols(f, x).fit(cov_type="HAC", cov_kwds={"maxlags": ml}) if hac else smf.ols(f, x).fit()
        ci = res.conf_int()
        tab = pd.DataFrame({"Współczynnik": res.params, "Błąd std.": res.bse, "p": res.pvalues,
                            "CI 95% od": ci[0], "CI 95% do": ci[1]})
        tab.index = [ETYKIETY.get(i, i) for i in tab.index]
        out[nazwa] = {"formula": f, "res": res, "tab": tab, "r2": res.rsquared, "r2adj": res.rsquared_adj,
                      "n": int(res.nobs), "data": x, "hac": hac}
    return out


def interpret_model(m, nazwa="M3: udział OZE + zapotrzebowanie"):
    """Opis modelu z jednostkami; bez wniosków przyczynowych."""
    if nazwa not in m:
        return "Za mało obserwacji do oszacowania modelu."
    r = m[nazwa]
    t = r["tab"]
    b = t.loc[ETYKIETY["OZE_Share_Pct"]]
    l = t.loc[ETYKIETY["Load_GW"]]
    def zn(p):
        return "istotny statystycznie (p < 0,05)" if p < 0.05 else "nieistotny statystycznie (p ≥ 0,05)"
    return (f"Model {nazwa.split(':')[0]} wyjaśnia **{pl(r['r2'] * 100, 0)}%** zmienności godzinowych cen RDN "
            f"(skorygowane R² = {pl(r['r2adj'], 2)}, n = {r['n']}). "
            f"Współczynnik przy udziale OZE wynosi **{pl(b['Współczynnik'], 1, True)} EUR/MWh** na każdy dodatkowy punkt procentowy udziału OZE "
            f"przy niezmienionym zapotrzebowaniu ({'ujemna' if b['Współczynnik'] < 0 else 'dodatnia'} zależność, {zn(b['p'])}). "
            f"Przy zapotrzebowaniu: **{pl(l['Współczynnik'], 1, True)} EUR/MWh** na każdy dodatkowy GW przy niezmienionym udziale OZE ({zn(l['p'])}). "
            f"To opis powiązań w danych obserwacyjnych, a nie efektu przyczynowego"
            + ("; błędy standardowe są odporne na autokorelację (HAC)." if r["hac"] else "; uwaga: błędy standardowe bez korekty HAC mogą być zaniżone."))


def diagnostics(w, nlags=24):
    """Diagnostyka modelu M3 (OLS): VIF, autokorelacja reszt (Breusch-Godfrey, Ljung-Box), heteroskedastyczność (Breusch-Pagan)."""
    x = w[["price_eur_mwh", "OZE_Share_Pct", "Load_GW"]].dropna()
    if len(x) < 100:
        return None
    res = smf.ols("price_eur_mwh ~ OZE_Share_Pct + Load_GW", x).fit()
    nl = min(nlags, len(x) // 10)
    exog = res.model.exog
    vif = {n: variance_inflation_factor(exog, i) for i, n in enumerate(res.model.exog_names) if n != "Intercept"}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)
        bg = acorr_breusch_godfrey(res, nlags=nl)
    lb = acorr_ljungbox(res.resid, lags=[nl], return_df=True).iloc[0]
    bp = het_breuschpagan(res.resid, exog)
    rows = [("Współliniowość: VIF (maks.)", max(vif.values()), np.nan, "problem" if max(vif.values()) > 5 else "bez zastrzeżeń"),
            (f"Autokorelacja reszt: Breusch-Godfrey (do {nl} opóźnień)", bg[0], bg[1], "problem" if bg[1] < 0.05 else "bez zastrzeżeń"),
            (f"Autokorelacja reszt: Ljung-Box ({nl} opóźnień)", lb["lb_stat"], lb["lb_pvalue"], "problem" if lb["lb_pvalue"] < 0.05 else "bez zastrzeżeń"),
            ("Heteroskedastyczność: Breusch-Pagan", bp[0], bp[1], "problem" if bp[1] < 0.05 else "bez zastrzeżeń")]
    tab = pd.DataFrame(rows, columns=["Test", "Statystyka", "p", "Wniosek"])
    problemy = [r[0] for r in rows if r[3] == "problem"]
    return {"tab": tab, "vif": vif, "problemy": problemy, "resid": res.resid, "fitted": res.fittedvalues, "n": len(x)}


def coef_stability(w, days):
    """Współczynnik przy udziale OZE (M3) w podokresach: 30 dni → tygodnie, 90 dni → 2 tygodnie, 12 mies. → miesiące kalendarzowe."""
    if days <= 7:
        return None
    x = w[["price_eur_mwh", "OZE_Share_Pct", "Load_GW", "timestamp_pl"]].dropna()
    if days <= 30:
        klucz = ((x.index - x.index.min()) // pd.Timedelta(days=7)).astype(int)
    elif days <= 90:
        klucz = ((x.index - x.index.min()) // pd.Timedelta(days=14)).astype(int)
    else:
        klucz = x["timestamp_pl"].dt.strftime("%Y-%m")
    rows = []
    for k, g in x.groupby(klucz):
        if len(g) < 100:
            continue
        r = smf.ols("price_eur_mwh ~ OZE_Share_Pct + Load_GW", g).fit(cov_type="HAC", cov_kwds={"maxlags": 12})
        ci = r.conf_int().loc["OZE_Share_Pct"]
        etyk = k if isinstance(k, str) else g["timestamp_pl"].iloc[0].strftime("%d.%m")
        rows.append({"podokres": etyk, "wsp": r.params["OZE_Share_Pct"], "lo": ci[0], "hi": ci[1], "n": len(g)})
    return pd.DataFrame(rows) if len(rows) >= 2 else None


# ---------------------------------------------------------------- ceny ujemne
def negative_prices(w, prog=50):
    p = w["price_eur_mwh"].dropna()
    if p.empty:
        return None
    neg = p < 0
    grid = pd.date_range(p.index.min(), p.index.max(), freq="h")
    m = neg.reindex(grid, fill_value=False)       # brak danych przerywa serię
    best, cur_len, best_end = 0, 0, None
    for t, v in m.items():
        cur_len = cur_len + 1 if v else 0
        if cur_len > best:
            best, best_end = cur_len, t
    loc = w.loc[p.index[neg]] if neg.any() else w.iloc[0:0]
    by_hour = loc.groupby("hour").size().reindex(range(24), fill_value=0)
    by_dow = loc.groupby("dow").size().reindex(range(7), fill_value=0)
    imin = p.idxmin()
    return {
        "n_neg": int(neg.sum()), "n_low": int((p < prog).sum()), "n": int(len(p)), "share_neg": neg.mean() * 100,
        "min_price": float(p.min()), "min_ts": w.loc[imin, "timestamp_pl"],
        "streak": int(best), "streak_start": (best_end - pd.Timedelta(hours=best - 1)).tz_convert(TZ_LOCAL) if best and best_end is not None else None,
        "by_hour": by_hour, "by_dow": by_dow,
        "top_hours": [int(h) for h in by_hour.sort_values(ascending=False).index[:3]] if neg.any() else [],
        "top_dow": [int(d) for d in by_dow.sort_values(ascending=False).index[:2]] if neg.any() else [],
    }


# ---------------------------------------------------------------- capacity factor
def capacity_hourly(w, inst, key):
    """Moc zainstalowana [MW] dla każdej godziny: stan na koniec POPRZEDNIEGO roku (dane API są roczne; to dolne oszacowanie mocy)."""
    if inst is None or key not in inst:
        return pd.Series(np.nan, index=w.index)
    rok = w["timestamp_pl"].dt.year
    return rok.map(lambda y: inst[key].get(y - 1, np.nan)).astype(float).set_axis(w.index)


def cf_value(w, inst, prod_col, key):
    cap = capacity_hourly(w, inst, key)
    ok = pd.concat([w[prod_col], cap], axis=1).dropna()
    if len(ok) < 24 or ok.iloc[:, 1].sum() == 0:
        return np.nan
    return ok.iloc[:, 0].sum() / ok.iloc[:, 1].sum()      # CF = Σ produkcja / Σ (moc × 1 h)


def cf_series(w, inst, prod_col, key, freq):
    cap = capacity_hourly(w, inst, key)
    x = pd.concat([w[prod_col].rename("p"), cap.rename("c")], axis=1).dropna()
    x = x.set_index(w.loc[x.index, "timestamp_pl"].dt.tz_localize(None))
    g = x.resample(freq).sum()
    n = x.resample(freq).count()["p"]
    s = (g["p"] / g["c"]).where(n >= (24 if freq == "D" else 24 * 5))
    return s.dropna()


# ---------------------------------------------------------------- sezonowość i miesiące
def monthly(d):
    """Zestawienie miesięczne (czas lokalny): udziały ważone energią, cena, kompletność."""
    x = d.copy()
    x["ym"] = x["timestamp_pl"].dt.strftime("%Y-%m")
    rows = []
    for ym, g in x.groupby("ym"):
        rok, mies = int(ym[:4]), int(ym[5:])
        oczek = pd.Period(ym).days_in_month * 24
        ms = mix_shares(g)
        rows.append({"ym": ym, "rok": rok, "mies": mies, "godz": int(g["OZE_Share_Pct"].notna().sum()), "kompletnosc": g["OZE_Share_Pct"].notna().sum() / oczek,
                     "oze": wmean_share(g), "pv": ms["Fotowoltaika"], "wiatr": ms["Wiatr"], "wegiel": ms["Węgiel"], "cena": g["price_eur_mwh"].mean(),
                     "co2": kpis(g)["co2"]})
    return pd.DataFrame(rows)


def season_compare(mon, min_compl=0.8):
    """Lato (VI–VIII) vs zima (XII–II), tylko miesiące z kompletnością ≥ 80%."""
    m = mon[mon["kompletnosc"] >= min_compl]
    lato, zima = m[m["mies"].isin([6, 7, 8])], m[m["mies"].isin([12, 1, 2])]
    if lato.empty or zima.empty:
        return None
    return pd.DataFrame({"Lato (VI–VIII)": lato[["oze", "pv", "wiatr", "wegiel", "cena"]].mean(),
                         "Zima (XII–II)": zima[["oze", "pv", "wiatr", "wegiel", "cena"]].mean()}).rename(
        index={"oze": "Udział OZE [%]", "pv": "Udział fotowoltaiki [%]", "wiatr": "Udział wiatru [%]", "wegiel": "Udział węgla [%]", "cena": "Średnia cena [EUR/MWh]"}), \
        (len(lato), len(zima))


# ---------------------------------------------------------------- sąsiedzi
def neighbors_summary(neigh, pl_w, end, days):
    """Porównanie krajów w tym samym oknie czasowym co analiza Polski."""
    rows = []
    zakres = lambda df: df[(df.index > end - pd.Timedelta(hours=24 * days)) & (df.index <= end)]
    def wiersz(nazwa, df, price_col="price_eur_mwh"):
        mw = {k: df["MW_" + k] if "MW_" + k in df else df.get(k) for k in KATEGORIE_ALL}
        mw = pd.DataFrame({k: v for k, v in mw.items() if v is not None})
        mw = mw.dropna(how="all")
        tot = mw.sum(axis=1).sum()
        if mw.empty or not tot:
            return None
        udz = {k: mw[k].sum() / tot * 100 if k in mw else 0.0 for k in KATEGORIE_ALL}
        return {"Kraj": nazwa, "oze": sum(udz[k] for k in KATEGORIE_OZE), "cena": df[price_col].mean(), "godz": int(len(mw)),
                "kompletnosc": len(mw) / (24 * days), **udz}
    base = wiersz("Polska", pl_w)
    if base:
        rows.append(base)
    if neigh is not None and not neigh.empty:
        for kraj, g in neigh.groupby("country"):
            r = wiersz(kraj, zakres(g.drop(columns="country")))
            if r:
                rows.append(r)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    pl_price = df.loc[df["Kraj"] == "Polska", "cena"]
    df["roznica_cena"] = df["cena"] - (pl_price.iloc[0] if len(pl_price) else np.nan)
    return df

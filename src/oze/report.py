"""Budowa sekcji raportu (wykresy Plotly, tabele, komunikaty). Wywoływane z plików .qmd."""
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from IPython.display import HTML, Markdown, display
from plotly.subplots import make_subplots

from . import analysis as A
from . import archive as AR
from .config import (COL_CENA, COL_EMISJE, COL_OZE, COL_TREND, DATA_DIR, DOWNLOADS_DIR, KATEGORIE_ALL,
                     KATEGORIE_OZE, KOLORY, LOKALIZACJE, PERIODS, TZ_LOCAL)
from .analysis import DNI, MIESIACE, pl

BEZ = "Przerwy na wykresach oznaczają brakujące dane (nie są uzupełniane)."


@dataclass
class Ctx:
    key: str
    days: int
    label: str
    d_all: pd.DataFrame
    end: pd.Timestamp
    cur: pd.DataFrame
    prev: pd.DataFrame | None
    k_cur: dict
    k_prev: dict | None
    cov_cur: float
    cov_prev: float
    meta: dict
    inst: pd.DataFrame | None
    neigh: pd.DataFrame | None
    now: pd.Timestamp
    fig_count: int = 0
    notes: list = field(default_factory=list)

    @property
    def start_pl(self):
        return self.cur["timestamp_pl"].iloc[0]

    @property
    def end_pl(self):
        return self.cur["timestamp_pl"].iloc[-1]

    @property
    def tag(self):
        return f"{self.key}_{self.start_pl:%Y%m%d}-{self.end_pl:%Y%m%d}"


C: Ctx | None = None


# ---------------------------------------------------------------- pomocnicze
def md(t):
    display(Markdown(t))


def html(t):
    display(HTML(t))


def komunikat(t, typ="info"):
    html(f'<div class="banner {typ}">{t}</div>')


def md_table(df, formats=None, index=True):
    """Tabela Markdown z formatowaniem liczb po polsku. formats: kolumna -> (liczba miejsc, znak?)."""
    formats = formats or {}
    cols = ([df.index.name or ""] if index else []) + list(df.columns)
    lines = ["| " + " | ".join(str(c) for c in cols) + " |", "|" + "|".join(["---"] + ["---:"] * (len(cols) - 1)) + "|"]
    for idx, r in df.iterrows():
        cells = [str(idx)] if index else []
        for c in df.columns:
            v = r[c]
            if isinstance(v, (int, float, np.floating, np.integer)) and not isinstance(v, bool):
                dec, sgn = formats.get(c, (1, False))
                cells.append("–" if pd.isna(v) else pl(float(v), dec, sgn))
            else:
                cells.append(str(v))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def style(fig, title, x=None, y=None, legend_below=True, height=None):
    fig.update_layout(title=dict(text=title, font=dict(size=15)), margin=dict(t=55, b=95 if legend_below else 50, l=60, r=30),
                      hovermode="x unified", font=dict(size=12))
    if legend_below:
        fig.update_layout(legend=dict(orientation="h", yanchor="top", y=-0.18, xanchor="center", x=0.5))
    if x:
        fig.update_xaxes(title_text=x)
    if y:
        fig.update_yaxes(title_text=y)
    if height:
        fig.update_layout(height=height)
    return fig


def show(fig, name):
    """Wyświetla wykres; przycisk aparatu w pasku wykresu zapisuje PNG z czytelną nazwą (okres, daty)."""
    C.fig_count += 1
    fig.show(config={"displaylogo": False, "responsive": True,
                     "toImageButtonOptions": {"format": "png", "filename": f"oze_{name}_{C.tag}", "scale": 2}})


def scatter(df, **kw):
    kw.setdefault("render_mode", "webgl" if len(df) > 3000 else "auto")
    kw.setdefault("opacity", 0.6)
    return px.scatter(df, **kw)


def pal(n):
    return KOLORY[n]


def aggregate(w, freq):
    """Agregacja do średnich dla dłuższych okresów (godzina → dzień/tydzień, czas lokalny)."""
    if freq == "h":
        return w.set_index("timestamp_pl")
    cols = [c for c in w.columns if w[c].dtype.kind == "f"]
    return w.set_index("timestamp_pl")[cols].resample(freq).mean()


def plot_freq():
    return "h" if C.days <= 30 else "D"


# ---------------------------------------------------------------- budowa kontekstu
def build(key, data_dir=DATA_DIR, now=None):
    """Wczytuje archiwum, wyznacza okno bieżące i poprzednie. Zwraca Ctx lub None (z komunikatem), gdy danych brak."""
    global C
    days = PERIODS[key]["days"]
    raw = AR.read_hourly(data_dir / "hourly_pl.csv")
    meta = json.loads((data_dir / "meta.json").read_text(encoding="utf-8")) if (data_dir / "meta.json").exists() else {"sources": {}}
    now = pd.Timestamp.now(tz="UTC") if now is None else now
    if raw.empty:
        komunikat("Archiwum danych jest puste. Uruchom <code>python scripts/update_data.py</code> lub poczekaj na pierwsze uruchomienie automatyzacji.", "bad")
        return None
    d = A.prepare(raw)
    end = A.last_hour(d)
    if end is None:
        komunikat("W archiwum nie ma kompletnych danych o produkcji energii.", "bad")
        return None
    cur = A.window(d, end, days)
    cov_cur = A.coverage(cur, days)
    if cov_cur < 0.5:
        dostepne = (end - d.index[d["OZE_Share_Pct"].notna()].min()).days
        komunikat(f"Za mało danych dla okresu „{PERIODS[key]['label']}”: pokrycie {pl(cov_cur * 100, 0)}% godzin "
                  f"(w archiwum jest ok. {dostepne} dni historii). Archiwum uzupełnia się z każdym uruchomieniem automatyzacji.", "warn")
        return None
    prev = A.window(d, end, days, offset=1)
    cov_prev = A.coverage(prev, days)
    prev = prev if cov_prev >= 0.5 else None
    inst = None
    if (data_dir / "installed_power_pl.csv").exists():
        inst = pd.read_csv(data_dir / "installed_power_pl.csv", index_col="rok")
    neigh = AR.read_hourly(data_dir / "hourly_neighbors.csv")
    C = Ctx(key, days, PERIODS[key]["label"], d, end, cur, prev, A.kpis(cur), A.kpis(prev) if prev is not None else None,
            cov_cur, cov_prev, meta, inst, neigh if not neigh.empty else None, now)
    return C


# ---------------------------------------------------------------- nagłówek, KPI, wnioski
def _stan_zrodel():
    s = [v.get("status") for v in C.meta.get("sources", {}).values()]
    return ("unavailable" if "unavailable" in s else "partial" if "partial" in s else "ok") if s else "unknown"


def header():
    tab = [("7d", "7 dni"), ("30d", "30 dni"), ("90d", "90 dni"), ("12m", "12 miesięcy")]
    sw = "".join(f'<a href="{PERIODS[k]["strona"]}" class="{"active" if k == C.key else ""}">{n}</a>' for k, n in tab)
    prev = (f"{C.prev['timestamp_pl'].iloc[0]:%d.%m.%Y} – {C.prev['timestamp_pl'].iloc[-1]:%d.%m.%Y}" if C.prev is not None else "brak kompletnych danych")
    upd = C.meta.get("updated_utc")
    upd_s = pd.Timestamp(upd).tz_convert(TZ_LOCAL).strftime("%d.%m.%Y %H:%M") if upd else "brak informacji"
    html(f'<div class="period-switch"><span>Okres analizy:</span>{sw}</div>'
         f'<p class="period-info"><b>{C.start_pl:%d.%m.%Y} – {C.end_pl:%d.%m.%Y}</b> (czas polski; ostatnia godzina z danymi: {C.end_pl:%d.%m %H:%M}) · '
         f'porównanie z: {prev} · dane pobrano: {upd_s} · kompletność okresu: {pl(C.cov_cur * 100, 0)}%</p>')
    stale = (C.now - C.end) > pd.Timedelta(hours=48)
    if stale:
        komunikat(f"<b>Dane nie są aktualne.</b> Ostatnia godzina z danymi o produkcji to {C.end_pl:%d.%m.%Y %H:%M}, "
                  f"czyli ponad 48 godzin temu. Szczegóły w zakładce „Jakość danych”.", "bad")
    elif _stan_zrodel() in ("partial", "unavailable"):
        komunikat("Część źródeł danych jest niedostępna lub niepełna. Raport korzysta z archiwum i pozostałych źródeł; "
                  "szczegóły w zakładce „Jakość danych”.", "warn")
    if C.cov_cur < 0.95:
        komunikat(f"W wybranym okresie brakuje {pl((1 - C.cov_cur) * 100, 0)}% godzin danych. Brakujące godziny nie są uzupełniane.", "warn")
    if C.prev is None:
        komunikat("Brak kompletnych danych z okresu porównawczego (poprzednie " + PERIODS[C.key]["nazwa"] + "), więc porównania zostały pominięte.", "info")


def _kolor(label):
    l = label.lower()
    return (COL_EMISJE if "emisyj" in l else COL_OZE if "oze" in l else pal("Wiatr") if "wiatr" in l
            else pal("Fotowoltaika") if "fotowolt" in l else COL_CENA if "cen" in l else "#111827")


def karta(label, value, delta=None, good_up=None, note=None):
    cls, txt = "", ""
    if delta is not None and good_up is not None:
        cls = "" if delta == 0 else (" good" if (delta > 0) == good_up else " bad")
        txt = f'<span class="n">{delta[1] if isinstance(delta, tuple) else ""}</span>'
    return None


def _card(label, value, delta_txt=None, delta_val=None, good_up=None, note=None):
    cls = ""
    if delta_val is not None and good_up is not None and delta_val != 0:
        cls = " good" if (delta_val > 0) == good_up else " bad"
    inner = ""
    if delta_txt:
        inner = f'<span class="n">{delta_txt}</span> <span class="s">vs poprzedni okres</span>'
    elif note:
        inner = f'<span class="s">{note}</span>'
    return (
        f'<div class="kpi" style="border-top-color:{_kolor(label)}">'
        f'<div class="l">{label}</div>'
        f'<div class="v">{value}</div>'
        f'<div class="d{cls}">{inner}</div></div>'
    )


def kpi_cards():
    k, p = C.k_cur, C.k_prev
    def d(key, unit, dec=1):
        if p is None or np.isnan(p[key]) or np.isnan(k[key]):
            return None, None
        x = k[key] - p[key]
        return f"{pl(x, dec, True)} {unit}", x
    t1, v1 = d("avg_oze", "pkt proc."); t2, v2 = d("max_oze", "pkt proc."); t3, v3 = d("avg_price", "EUR/MWh", 0); t4, v4 = d("min_price", "EUR/MWh", 0)
    cards = [
        _card("Średni udział OZE", f"{pl(k['avg_oze'])}%", t1, v1, True),
        _card("Maks. udział OZE", f"{pl(k['max_oze'])}%", t2, v2, True),
        _card("Średnia cena RDN", f"{pl(k['avg_price'], 0)} <small>EUR/MWh</small>", t3, v3, False),
        _card("Minimalna cena RDN", f"{pl(k['min_price'], 0)} <small>EUR/MWh</small>", t4, v4, False),
    ]
    html('<div class="kpi-row">' + "".join(cards) + "</div>")


def insights_panel():
    n = PERIODS[C.key]["nazwa"]
    ins = A.insights(C.cur, C.prev, C.k_cur, C.k_prev, f"poprzedniego okresu ({n})", f"poprzednim okresie ({n})")
    ikon = {"good": "▲", "bad": "▼", "neutral": "●"}
    items = []
    for i in ins:
        kl = {"good": "good", "bad": "bad"}.get(i["ocena"], "flat")
        import re as _re
        txt = _re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", i["tekst"])
        items.append(f'<li class="{kl}"><span class="tag">{i["wskaznik"]}</span> {txt}</li>')
    html('<ul class="insights">' + "".join(items) + "</ul>")


def export_row():
    """CSV z danymi godzinowymi wybranego okresu + przycisk zapisu raportu jako PDF (druk przeglądarki)."""
    DOWNLOADS_DIR.mkdir(exist_ok=True)
    w = C.cur
    out = pd.DataFrame({"czas_utc": w.index.strftime("%Y-%m-%dT%H:%M:%SZ"), "czas_polski": w["timestamp_pl"].dt.strftime("%Y-%m-%d %H:%M")})
    for k in KATEGORIE_ALL:
        nazwa = k.lower().replace(" ", "_").translate(str.maketrans("ąćęłńóśźż", "acelnoszz"))
        out[f"produkcja_{nazwa}_MW"] = w["MW_" + k].values
    out["produkcja_ogolem_MW"] = w["Total_Gen_MW"].values
    out["zapotrzebowanie_MW"] = w["Load"].values
    out["udzial_oze_proc"] = w["OZE_Share_Pct"].values
    out["wiatr_srednia_6_lokalizacji_kmh"] = w["wind_mean_kmh"].values
    out["promieniowanie_srednia_Wm2"] = w["solar_mean_wm2"].values
    out["temperatura_srednia_C"] = w["temp_mean_c"].values
    out["intensywnosc_emisyjna_gCO2_kWh"] = w["CO2_g_kwh"].values
    lic = (C.meta.get("price_license") or "")
    price_ok = "cc by" in lic.lower()
    if price_ok:
        out["cena_rdn_EUR_MWh"] = w["price_eur_mwh"].values
    path = DOWNLOADS_DIR / f"oze_pl_dane_godzinowe_{C.tag}.csv"
    out.round(3).to_csv(path, index=False)
    nota = "" if price_ok else " Kolumna z cenami RDN jest pominięta, bo licencja źródła nie pozwala jej potwierdzić jako otwartej (zob. zakładka „Jakość danych”)."
    html(f'<div class="export-row"><a class="btn-export" href="downloads/{path.name}" download>Pobierz CSV (dane godzinowe)</a>'
         f'<a class="btn-export" href="#" onclick="window.print();return false;">Zapisz jako PDF (drukuj stronę)</a>'
         f'<span class="hint">Wykresy można zapisać jako PNG przyciskiem aparatu w prawym górnym rogu wykresu.{nota}</span></div>')


# ---------------------------------------------------------------- zakładka: Miks i OZE
def sec_mix():
    w = aggregate(C.cur, plot_freq())
    raw = C.cur.set_index("timestamp_pl") if plot_freq() == "h" else aggregate(C.cur, "D")
    serie = {"Węgiel kamienny": raw.get("Fossil hard coal"), "Węgiel brunatny": raw.get("Fossil brown coal/lignite"),
             "Gaz": w["MW_Gaz"], "Jądrowa": w["MW_Jądrowa"], "Wiatr": w["MW_Wiatr"], "Fotowoltaika": w["MW_Fotowoltaika"],
             "Biomasa": w["MW_Biomasa"], "Woda": w["MW_Woda"], "Inne OZE": w["MW_Inne OZE"]}
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    for nazwa, s in serie.items():
        if s is None or s.fillna(0).abs().sum() == 0:
            continue
        fig.add_trace(go.Scatter(x=s.index, y=s, name=nazwa, stackgroup="one", mode="lines", line=dict(width=0.3, color=pal(nazwa)),
                                 fillcolor=pal(nazwa)), secondary_y=False)
    fig.add_trace(go.Scatter(x=w.index, y=w["price_eur_mwh"], name="Cena RDN", line=dict(color=COL_CENA, width=2, dash="dot")), secondary_y=True)
    jedn = "średnia godzinowa" if plot_freq() == "h" else "średnia dobowa"
    style(fig, f"Produkcja energii według źródeł i cena RDN ({jedn})", "Data (czas polski)")
    fig.update_yaxes(title_text="Moc [MW]", secondary_y=False)
    fig.update_yaxes(title_text="Cena RDN [EUR/MWh]", secondary_y=True)
    show(fig, "miks_cena")
    md(BEZ)

    md("### Struktura OZE\n\nPodział energii odnawialnej na źródła. „Inne OZE” to serie, które Energy-Charts podaje osobno "
       "(np. geotermia, odpady odnawialne, „other renewables”); kolory są takie same na wszystkich wykresach.")
    oze = {k: C.cur["MW_" + k].sum() / 1000 for k in KATEGORIE_OZE}
    oze = pd.Series({k: v for k, v in oze.items() if v > 0}).sort_values(ascending=False)
    udz = oze / oze.sum() * 100
    fig = go.Figure(go.Bar(x=udz.values, y=udz.index, orientation="h", marker_color=[pal(k) for k in udz.index],
                           text=[f"{pl(u, 0)}% ({pl(oze[k], 1)} GWh)" for k, u in udz.items()], textposition="outside", cliponaxis=False))
    style(fig, f"Z czego pochodzi energia odnawialna ({C.label})", "Udział w produkcji z OZE [%]", legend_below=False, height=300)
    fig.update_layout(hovermode="closest")
    fig.update_xaxes(range=[0, udz.max() * 1.35])
    fig.update_yaxes(autorange="reversed")
    show(fig, "struktura_oze_udzial")
    fig = go.Figure()
    for k in KATEGORIE_OZE:
        if k in oze.index:
            fig.add_trace(go.Scatter(x=w.index, y=w["MW_" + k], name=k, stackgroup="one", mode="lines",
                                     line=dict(width=0.3, color=pal(k)), fillcolor=pal(k)))
    style(fig, f"Moc z OZE według źródeł ({jedn})", "Data (czas polski)", "Moc [MW]")
    show(fig, "struktura_oze_moc")

    md("### Współczynnik wykorzystania mocy (Capacity Factor)\n\n**CF = produkcja energii / (moc zainstalowana × czas)**. "
       "Energy-Charts podaje moc zainstalowaną tylko w ujęciu rocznym (stan na koniec roku). Dla godzin danego roku używamy mocy "
       "z końca roku poprzedniego, więc CF jest oszacowaniem górnym (w trakcie roku moc rośnie).")
    inst = C.inst.to_dict() if C.inst is not None else None
    instd = {k: {int(i): v for i, v in C.inst[k].dropna().items()} for k in C.inst.columns} if C.inst is not None else None
    typy = [("Wiatr (lądowy)", "Wind onshore", "wind_onshore_mw", pal("Wiatr")), ("Fotowoltaika", "Solar", "solar_mw", pal("Fotowoltaika"))]
    cards, serie_cf = [], {}
    for etyk, kol, klucz, col in typy:
        if kol not in C.d_all.columns or instd is None or klucz not in instd:
            continue
        now_cf = A.cf_value(C.cur, instd, kol, klucz)
        if np.isnan(now_cf):
            continue
        prev_cf = A.cf_value(C.prev, instd, kol, klucz) if C.prev is not None else np.nan
        dtxt = None if np.isnan(prev_cf) else f"{pl((now_cf - prev_cf) * 100, 1, True)} pkt proc."
        cards.append(_card(f"Wykorzystanie mocy: {etyk}", f"{pl(now_cf * 100)}%", dtxt, None if np.isnan(prev_cf) else now_cf - prev_cf, True))
        serie_cf[etyk] = (kol, klucz, col)
    if not cards:
        komunikat("Brak wiarygodnych danych o mocy zainstalowanej dla tego okresu (Energy-Charts nie zwróciło serii rocznych lub brakuje roku "
                  "poprzedzającego). Wskaźnik nie jest liczony na podstawie założeń.", "warn")
        return
    html('<div class="kpi-row">' + "".join(cards) + "</div>")
    freq = "D" if C.days <= 30 else "W" if C.days <= 90 else "ME"
    fig = go.Figure()
    for etyk, (kol, klucz, col) in serie_cf.items():
        s = A.cf_series(C.cur, instd, kol, klucz, freq)
        if len(s):
            fig.add_trace(go.Scatter(x=s.index, y=s * 100, name=etyk, mode="lines+markers", line=dict(color=col, width=2.5)))
    nazwa_f = {"D": "dobowy", "W": "tygodniowy", "ME": "miesięczny"}[freq]
    style(fig, f"Wskaźnik wykorzystania mocy ({nazwa_f})", "Data", "CF [%]")
    show(fig, "capacity_factor")
    if C.key == "12m":
        rows = []
        for etyk, (kol, klucz, col) in serie_cf.items():
            s = A.cf_series(C.d_all, instd, kol, klucz, "ME")
            if len(s):
                m = s.groupby(s.index.month).mean() * 100
                rows.append(pd.Series(m, name=etyk))
        if rows:
            t = pd.DataFrame(rows).T
            t.index = [MIESIACE[i - 1] for i in t.index]
            t.index.name = "Miesiąc"
            md("**Sezonowość wskaźnika (średnie CF z dostępnych miesięcy, %)**\n\n" + md_table(t, {c: (1, False) for c in t.columns}))


# ---------------------------------------------------------------- zakładka: Ceny
def sec_prices():
    w = C.cur
    prof = w.groupby("hour").agg(oze=("OZE_Share_Pct", "mean"), cena=("price_eur_mwh", "mean"), load=("Load_GW", "mean")).reset_index()
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Scatter(x=prof["hour"], y=prof["oze"], name="Średni udział OZE [%]", mode="lines+markers", line=dict(color=COL_OZE, width=3)), secondary_y=False)
    fig.add_trace(go.Scatter(x=prof["hour"], y=prof["cena"], name="Średnia cena RDN", mode="lines+markers", line=dict(color=COL_CENA, dash="dot")), secondary_y=True)
    style(fig, "Typowa doba: udział OZE i cena (średnie godzinowe)", "Godzina doby (czas polski)")
    fig.update_xaxes(dtick=2)
    fig.update_yaxes(title_text="Udział OZE [%]", secondary_y=False)
    fig.update_yaxes(title_text="Cena RDN [EUR/MWh]", secondary_y=True)
    show(fig, "typowa_doba")
    md(f"Średni udział OZE jest najwyższy około godz. **{int(prof.loc[prof['oze'].idxmax(), 'hour'])}:00**, a średnia cena najwyższa około "
       f"**{int(prof.loc[prof['cena'].idxmax(), 'hour'])}:00** i najniższa około **{int(prof.loc[prof['cena'].idxmin(), 'hour'])}:00**. "
       "Profil dobowy miesza wpływ OZE z wpływem pory dnia (popyt), dlatego sama korelacja nie wystarcza, co pokazują modele w zakładce „Statystyka”.")

    md("### Ceny ujemne i niskie")
    n = A.negative_prices(w)
    if n is None:
        komunikat("Brak danych o cenach w wybranym okresie.", "warn")
        return
    cards = [
        _card("Godziny z ceną poniżej zera", f"{n['n_neg']}", note=f"{pl(n['share_neg'], 1)}% godzin z danymi o cenie ({n['n']})"),
        _card("Godziny z ceną poniżej 50 EUR/MWh", f"{n['n_low']}", note=f"{pl(n['n_low'] / n['n'] * 100, 1)}% godzin"),
        _card("Najniższa cena", f"{pl(n['min_price'], 1)} <small>EUR/MWh</small>", note=f"{n['min_ts']:%d.%m.%Y, %H:%M}"),
        _card("Najdłuższa seria cen ujemnych", f"{n['streak']} <small>godz.</small>",
              note=(f"od {n['streak_start']:%d.%m, %H:%M}" if n["streak_start"] is not None else "brak cen ujemnych")),
    ]
    html('<div class="kpi-row">' + "".join(cards) + "</div>")
    if n["n_neg"] == 0:
        md(f"W wybranym okresie cena RDN nie spadła poniżej zera. Najniższa cena to {pl(n['min_price'], 1)} EUR/MWh.")
    else:
        top_h = ", ".join(f"{h}:00" for h in n["top_hours"])
        top_d = ", ".join(DNI[d] for d in n["top_dow"])
        md(f"Ceny ujemne najczęściej występowały około godz. **{top_h}** oraz w dni: **{top_d}**.")
        fig = make_subplots(rows=1, cols=2, subplot_titles=("Według godziny doby", "Według dnia tygodnia"))
        fig.add_trace(go.Bar(x=list(range(24)), y=n["by_hour"].values, marker_color=COL_CENA, showlegend=False), row=1, col=1)
        fig.add_trace(go.Bar(x=DNI, y=n["by_dow"].values, marker_color=COL_CENA, showlegend=False), row=1, col=2)
        style(fig, "Rozkład godzin z ceną ujemną", legend_below=False)
        fig.update_yaxes(title_text="Liczba godzin", row=1, col=1)
        fig.update_xaxes(title_text="Godzina (czas polski)", dtick=2, row=1, col=1)
        fig.update_layout(hovermode="closest")
        show(fig, "ceny_ujemne_rozklad")
    x = w[["price_eur_mwh", "PV_Share_Pct", "Load_GW"]].dropna()
    if len(x) >= 48:
        md("**Fotowoltaika, zapotrzebowanie i cena.** Poniższe wykresy pokazują powiązania statystyczne, a nie związek przyczynowy.")
        rho_pv = x["PV_Share_Pct"].corr(x["price_eur_mwh"], method="spearman")
        rho_l = x["Load_GW"].corr(x["price_eur_mwh"], method="spearman")
        c1 = scatter(x, x="PV_Share_Pct", y="price_eur_mwh", color_discrete_sequence=[pal("Fotowoltaika")], trendline="ols", trendline_color_override=COL_TREND,
                     labels={"PV_Share_Pct": "Udział fotowoltaiki w produkcji [%]", "price_eur_mwh": "Cena RDN [EUR/MWh]"})
        style(c1, f"Cena a udział fotowoltaiki (Spearman ρ = {pl(rho_pv, 2)})", legend_below=False); c1.update_layout(hovermode="closest")
        show(c1, "cena_vs_pv")
        c2 = scatter(x, x="Load_GW", y="price_eur_mwh", color_discrete_sequence=[COL_CENA], trendline="ols", trendline_color_override=COL_TREND,
                     labels={"Load_GW": "Zapotrzebowanie [GW]", "price_eur_mwh": "Cena RDN [EUR/MWh]"})
        style(c2, f"Cena a zapotrzebowanie (Spearman ρ = {pl(rho_l, 2)})", legend_below=False); c2.update_layout(hovermode="closest")
        show(c2, "cena_vs_zapotrzebowanie")
        if n["n_neg"] >= 3:
            neg = x["price_eur_mwh"] < 0
            t = pd.DataFrame({"Godziny z ceną ujemną": [x.loc[neg, "PV_Share_Pct"].mean(), x.loc[neg, "Load_GW"].mean()],
                              "Pozostałe godziny": [x.loc[~neg, "PV_Share_Pct"].mean(), x.loc[~neg, "Load_GW"].mean()]},
                             index=["Średni udział fotowoltaiki [%]", "Średnie zapotrzebowanie [GW]"])
            t.index.name = "Wskaźnik"
            md(md_table(t, {c: (1, False) for c in t.columns}))
    md("### Cena a udział OZE i wiatr")
    d = C.cur[["OZE_Share_Pct", "price_eur_mwh", "wind_slupsk_kmh"]].dropna(subset=["OZE_Share_Pct", "price_eur_mwh"])
    f = scatter(d, x="OZE_Share_Pct", y="price_eur_mwh", color="wind_slupsk_kmh", color_continuous_scale="Teal", trendline="ols", trendline_color_override=COL_TREND,
                labels={"OZE_Share_Pct": "Udział OZE w produkcji [%]", "price_eur_mwh": "Cena RDN [EUR/MWh]", "wind_slupsk_kmh": "Wiatr 100 m, Słupsk [km/h]"})
    style(f, f"Cena a udział OZE (kolor: wiatr na Pomorzu, {C.label})", legend_below=False); f.update_layout(hovermode="closest")
    show(f, "cena_vs_oze")
    if "Load_GW" in C.cur and C.cur["Residual_Load_GW"].notna().sum() > 48:
        md("**Obciążenie rezydualne** to zapotrzebowanie pomniejszone o produkcję z wiatru i fotowoltaiki, czyli to, co muszą pokryć pozostałe elektrownie.")
        d = C.cur[["Residual_Load_GW", "price_eur_mwh"]].dropna()
        f = scatter(d, x="Residual_Load_GW", y="price_eur_mwh", color_discrete_sequence=[COL_CENA], trendline="ols", trendline_color_override=COL_TREND,
                    labels={"Residual_Load_GW": "Obciążenie rezydualne [GW]", "price_eur_mwh": "Cena RDN [EUR/MWh]"})
        style(f, "Cena a obciążenie rezydualne", legend_below=False); f.update_layout(hovermode="closest")
        show(f, "cena_vs_obciazenie_rezydualne")


# ---------------------------------------------------------------- zakładka: Statystyka
def sec_stats():
    w = C.cur
    md("### Korelacje")
    c = A.correlations(w)
    if c is None:
        komunikat("Za mało kompletnych obserwacji do policzenia korelacji.", "warn")
    else:
        pe, sp = c["pearson"], c["spearman"]
        fig = make_subplots(rows=1, cols=2, subplot_titles=("Pearson", "Spearman"), horizontal_spacing=0.18)
        for i, m in enumerate([pe, sp], start=1):
            fig.add_trace(go.Heatmap(z=m.values, x=m.columns, y=m.index, zmin=-1, zmax=1, colorscale="RdBu_r", showscale=(i == 2),
                                     text=np.round(m.values, 2), texttemplate="%{text}", colorbar=dict(title="r")), row=1, col=i)
        style(fig, f"Macierz korelacji (n = {c['n']} godzin)", legend_below=False, height=480)
        fig.update_layout(hovermode="closest", margin=dict(l=150, b=150))
        fig.update_yaxes(autorange="reversed")
        show(fig, "macierz_korelacji")
        t = A.corr_table_with_price(c).set_index("Zmienna")
        md("**Korelacje z ceną RDN**\n\n" + md_table(t, {"Pearson": (2, True), "Spearman": (2, True)}) +
           "\n\nWspółczynnik Pearsona mierzy zależność liniową, Spearmana monotoniczną (odporny na wartości odstające). Korelacja nie oznacza przyczynowości.")

    md("### Regresja OLS ceny godzinowej")
    m = A.fit_models(w)
    if not m:
        komunikat("Za mało obserwacji do oszacowania modeli.", "warn")
        return
    por = pd.DataFrame({n: {"R²": r["r2"], "Skorygowane R²": r["r2adj"], "Liczba obserwacji": r["n"]} for n, r in m.items()}).T
    por.index.name = "Model"
    md("Błędy standardowe są odporne na autokorelację i heteroskedastyczność (HAC, Newey-West).\n\n" +
       md_table(por, {"R²": (3, False), "Skorygowane R²": (3, False), "Liczba obserwacji": (0, False)}))
    for nazwa, r in m.items():
        md(f"**{nazwa}**\n\n" + md_table(r["tab"], {"Współczynnik": (2, True), "Błąd std.": (2, False), "p": (3, False), "CI 95% od": (2, True), "CI 95% do": (2, True)}))
    md(A.interpret_model(m))

    md("### Diagnostyka modelu M3")
    dg = A.diagnostics(w)
    if dg is None:
        komunikat("Za mało obserwacji do diagnostyki.", "warn")
    else:
        tab = dg["tab"].set_index("Test")
        md(md_table(tab, {"Statystyka": (2, False), "p": (4, False)}))
        if dg["problemy"]:
            auto = any("Autokorelacja" in p for p in dg["problemy"])
            het = any("Heteroskedastyczność" in p for p in dg["problemy"])
            vif = any("VIF" in p for p in dg["problemy"])
            uwagi = []
            if auto:
                uwagi.append("reszty są skorelowane w czasie, więc zwykłe błędy standardowe OLS byłyby zaniżone")
            if het:
                uwagi.append("wariancja reszt nie jest stała, więc zwykłe błędy standardowe OLS są niewiarygodne")
            if vif:
                uwagi.append("zmienne objaśniające są silnie współliniowe, więc pojedyncze współczynniki są niestabilne")
            md("**Testy wskazują na problemy** (" + "; ".join(p.split(":")[0].lower() + (": " + p.split(":")[1].strip() if ":" in p else "") for p in dg["problemy"]) + "): "
               + "; ".join(uwagi) + ". Dlatego raportujemy błędy HAC, a oszacowania traktujemy jako opis powiązań w danych, nie przyczynowy wpływ OZE na cenę; "
               "model nie nadaje się do prognoz.")
        else:
            md("Testy nie wskazują problemów, co nie oznacza, że model jest poprawnie określony (pomija m.in. ceny paliw, import i dostępność elektrowni).")
        fig = make_subplots(rows=1, cols=2, subplot_titles=("Reszty a wartości dopasowane", "Reszty w czasie"))
        fig.add_trace(go.Scattergl(x=dg["fitted"], y=dg["resid"], mode="markers", marker=dict(color=COL_CENA, opacity=0.4, size=5), showlegend=False), row=1, col=1)
        idx = dg["resid"].index
        fig.add_trace(go.Scattergl(x=idx.tz_convert(TZ_LOCAL), y=dg["resid"], mode="lines", line=dict(color=COL_CENA, width=1), showlegend=False), row=1, col=2)
        style(fig, "Analiza reszt modelu M3", legend_below=False)
        fig.update_layout(hovermode="closest")
        fig.update_xaxes(title_text="Wartość dopasowana [EUR/MWh]", row=1, col=1)
        fig.update_yaxes(title_text="Reszta [EUR/MWh]", row=1, col=1)
        show(fig, "reszty")
    st = A.coef_stability(w, C.days)
    md("### Stabilność współczynnika przy udziale OZE w podokresach")
    if st is None:
        md("Okres jest zbyt krótki na ocenę stabilności (potrzeba co najmniej dwóch podokresów po ≥100 godzin). Zobacz strony 30 dni, 90 dni i 12 miesięcy.")
    else:
        fig = go.Figure(go.Scatter(x=st["podokres"], y=st["wsp"], mode="markers", marker=dict(color=COL_OZE, size=9),
                                   error_y=dict(type="data", symmetric=False, array=st["hi"] - st["wsp"], arrayminus=st["wsp"] - st["lo"], color=COL_OZE)))
        fig.add_hline(y=0, line_dash="dot", line_color="#6b7280")
        style(fig, "Współczynnik przy udziale OZE w modelu M3 (95% CI, HAC)", "Podokres", "EUR/MWh na 1 pkt proc. udziału OZE", legend_below=False)
        fig.update_layout(hovermode="closest")
        show(fig, "stabilnosc_wspolczynnika")
        znaki = (st["wsp"] > 0).sum(), (st["wsp"] < 0).sum()
        md(f"Współczynnik był ujemny w {znaki[1]} z {len(st)} podokresów i dodatni w {znaki[0]}. "
           + ("Zmiana znaku lub szerokie przedziały ufności świadczą o niestabilności zależności w czasie." if min(znaki) > 0 else
              "Znak współczynnika jest taki sam we wszystkich podokresach, ale jego wielkość może się wyraźnie różnić."))


# ---------------------------------------------------------------- zakładka: Pogoda
def sec_weather():
    w = C.cur
    md("Pogoda pochodzi z 6 miast: **" + ", ".join(LOKALIZACJE) + "** (Open-Meteo; dane starsze niż ok. 10 dni z reanalizy, nowsze z prognozy). "
       "To prosta średnia arytmetyczna, **niewarzona mocą instalacji** i niereprezentatywna dla całej Polski: duże farmy wiatrowe stoją głównie na północy i "
       "zachodzie kraju, a fotowoltaika jest rozproszona. Niska wartość R² wynika w dużej mierze z tego ograniczenia (oraz z ograniczeń sieci i redukcji produkcji).")
    specs = [("wind_mean_kmh", "Wind_MW", "Wiatr a produkcja z wiatru", "Średnia prędkość wiatru na 100 m [km/h]", "Produkcja z wiatru [MW]", pal("Wiatr")),
             ("solar_mean_wm2", "Solar_MW", "Promieniowanie a produkcja z fotowoltaiki", "Średnie promieniowanie krótkofalowe [W/m²]", "Produkcja z fotowoltaiki [MW]", pal("Fotowoltaika")),
             ("temp_mean_c", "Load_GW", "Temperatura a zapotrzebowanie", "Średnia temperatura 2 m [°C]", "Zapotrzebowanie [GW]", COL_CENA)]
    for x, y, tytul, xl, yl, col in specs:
        d = w[[x, y]].dropna()
        if len(d) < 48:
            komunikat(f"Za mało danych do wykresu: {tytul.lower()}.", "warn")
            continue
        f = scatter(d, x=x, y=y, color_discrete_sequence=[col], trendline="ols", trendline_color_override=COL_TREND, labels={x: xl, y: yl})
        r2 = px.get_trendline_results(f).iloc[0]["px_fit_results"].rsquared
        rho = d[x].corr(d[y], method="spearman")
        style(f, f"{tytul} (R² = {pl(r2, 2)}, Spearman ρ = {pl(rho, 2)})", legend_below=False); f.update_layout(hovermode="closest")
        show(f, "pogoda_" + y.lower())
    md("Zapotrzebowanie zależy od temperatury nieliniowo (ogrzewanie zimą, klimatyzacja latem), a od pory dnia i dnia tygodnia silnie niezależnie od pogody, "
       "więc prosta regresja liniowa jest tylko przybliżeniem.")

    md("### Prognoza pogody na kolejne dni")
    f = C.d_all[(C.d_all.index > C.end) & C.d_all["wind_mean_kmh"].notna()]
    f = f[f["weather_source"].astype(str).str.contains("forecast")] if "weather_source" in f else f
    if len(f) < 24:
        md("Brak zapisanej prognozy pogody w archiwum.")
        return
    f = f.assign(t=f["timestamp_pl"])
    fw, cw = f["wind_mean_kmh"].mean(), C.cur["wind_mean_kmh"].mean()
    fs, cs = f["solar_mean_wm2"].mean(), C.cur["solar_mean_wm2"].mean()
    md(f"Prognozowana średnia prędkość wiatru (średnia z 6 miast, 100 m) na najbliższe dni wynosi **{pl(fw)} km/h**, czyli **{pl((fw / cw - 1) * 100, 0, True)}%** "
       f"względem wybranego okresu ({pl(cw)} km/h). Średnie promieniowanie: **{pl(fs, 0)} W/m²** ({pl((fs / cs - 1) * 100, 0, True)}%). "
       "Silniejszy wiatr zwykle oznacza wyższy udział OZE, ale to ogólna tendencja, a nie prognoza cen.")
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Scatter(x=f["t"], y=f["wind_mean_kmh"], name="Wiatr 100 m [km/h]", line=dict(color=pal("Wiatr"), width=2)), secondary_y=False)
    fig.add_trace(go.Scatter(x=f["t"], y=f["solar_mean_wm2"], name="Promieniowanie [W/m²]", fill="tozeroy", line=dict(color=pal("Fotowoltaika"), width=1), opacity=0.6), secondary_y=True)
    style(fig, "Prognoza wiatru i promieniowania (średnia z 6 lokalizacji)", "Data (czas polski)")
    fig.update_yaxes(title_text="Wiatr [km/h]", secondary_y=False)
    fig.update_yaxes(title_text="Promieniowanie [W/m²]", secondary_y=True)
    show(fig, "prognoza_pogody")


# ---------------------------------------------------------------- zakładka: Emisje
def sec_emissions():
    k, p = C.k_cur, C.k_prev
    if np.isnan(k["co2"]):
        komunikat("Brak danych do oszacowania intensywności emisyjnej.", "warn")
        return
    md("**Intensywność emisyjna miksu** (g CO₂-eq na kWh) to średnia ważona produkcją ze współczynnikami **cyklu życia** (mediany IPCC AR5) dla każdego źródła. "
       "To szacunek orientacyjny, a nie emisje bezpośrednie z kominów ani oficjalne dane pomiarowe. Dla węgla brunatnego przyjęto wartość taką jak dla kamiennego "
       "(rzeczywiste emisje są wyższe), a źródła bez współczynnika (m.in. olej, odpady, szczytowo-pompowe) pominięto.")
    ms_c = A.mix_shares(C.cur)
    fos_c = ms_c["Węgiel"] + ms_c["Gaz"]
    cards = [_card("Średnia intensywność emisyjna", f"{pl(k['co2'], 0)} <small>g CO₂/kWh</small>",
                   *( (f"{pl(k['co2'] - p['co2'], 0, True)} g/kWh", k["co2"] - p["co2"]) if p is not None and not np.isnan(p["co2"]) else (None, None)), False),
             _card("Udział węgla i gazu w miksie", f"{pl(fos_c)}%")]
    if p is not None:
        ms_p = A.mix_shares(C.prev)
        fos_p = ms_p["Węgiel"] + ms_p["Gaz"]
        cards[1] = _card("Udział węgla i gazu w miksie", f"{pl(fos_c)}%", f"{pl(fos_c - fos_p, 1, True)} pkt proc.", fos_c - fos_p, False)
    html('<div class="kpi-row">' + "".join(cards) + "</div>")
    w = aggregate(C.cur, plot_freq())
    fig = go.Figure(go.Scatter(x=w.index, y=w["CO2_g_kwh"], line=dict(color=COL_EMISJE, width=2)))
    if C.prev is not None:
        pw = aggregate(C.prev, plot_freq())
        shift = C.cur["timestamp_pl"].iloc[0] - C.prev["timestamp_pl"].iloc[0]
        fig.add_trace(go.Scatter(x=pw.index + shift, y=pw["CO2_g_kwh"], line=dict(color=COL_EMISJE, width=1.5, dash="dot"), opacity=0.55, name="Poprzedni okres (przesunięty)"))
        fig.update_layout(showlegend=True)
    else:
        fig.update_layout(showlegend=False)
    style(fig, "Intensywność emisyjna miksu w czasie (orientacyjnie)", "Data (czas polski)", "g CO₂-eq/kWh", legend_below=C.prev is not None)
    show(fig, "emisje_czas")
    d = C.cur[["CO2_g_kwh", "OZE_Share_Pct"]].dropna()
    if len(d) >= 48:
        f = scatter(d, x="OZE_Share_Pct", y="CO2_g_kwh", color_discrete_sequence=[COL_EMISJE], trendline="ols", trendline_color_override=COL_TREND,
                    labels={"OZE_Share_Pct": "Udział OZE [%]", "CO2_g_kwh": "g CO₂-eq/kWh"})
        res = px.get_trendline_results(f).iloc[0]["px_fit_results"]
        style(f, f"Intensywność emisyjna a udział OZE (R² = {pl(res.rsquared, 2)})", legend_below=False); f.update_layout(hovermode="closest")
        show(f, "emisje_vs_oze")
        md(f"Każdy dodatkowy punkt procentowy udziału OZE wiąże się ze zmianą szacowanej intensywności o **{pl(res.params[1], 1, True)} g CO₂/kWh** "
           "(zależność statystyczna; część powiązania jest wbudowana w sposób liczenia, bo OZE mają niskie współczynniki).")
    if p is not None:
        ms_p = A.mix_shares(C.prev)
        t = pd.DataFrame({"Poprzedni okres": ms_p, "Bieżący okres": ms_c})
        t["Zmiana [pkt proc.]"] = t["Bieżący okres"] - t["Poprzedni okres"]
        t = t[(t[["Poprzedni okres", "Bieżący okres"]].fillna(0).abs().sum(axis=1) > 0)]
        t.index.name = "Kategoria (udział w produkcji, %)"
        md("**Zmiany udziałów w miksie**\n\n" + md_table(t, {"Zmiana [pkt proc.]": (1, True)}))

    md("### Wypieranie paliw kopalnych")
    d = C.cur[["RES_MW", "Fossil_MW", "Load_GW"]].dropna()
    if len(d) < 48:
        return
    f = scatter(d, x="RES_MW", y="Fossil_MW", color_discrete_sequence=[pal("Węgiel")], trendline="ols", trendline_color_override=COL_TREND,
                labels={"RES_MW": "Wiatr + fotowoltaika [MW]", "Fossil_MW": "Węgiel + gaz [MW]"})
    style(f, "Produkcja z węgla i gazu a produkcja z wiatru i słońca", legend_below=False); f.update_layout(hovermode="closest")
    show(f, "wypieranie_paliw")
    import statsmodels.formula.api as smf
    b = smf.ols("Fossil_MW ~ RES_MW + Load_GW", d).fit(cov_type="HAC", cov_kwds={"maxlags": min(24, len(d) // 10)}).params["RES_MW"]
    md(f"Każde dodatkowe **1000 MW** z wiatru i fotowoltaiki wiązało się (przy kontroli zapotrzebowania) ze zmianą produkcji z węgla i gazu o około **{pl(b * 1000, 0, True)} MW**. "
       "Wartość bliska −1000 MW oznacza pełne wypieranie, mniejsza co do modułu oznacza, że część nadwyżki idzie na eksport, magazynowanie lub ograniczanie produkcji. To zależność statystyczna.")


# ---------------------------------------------------------------- zakładka: sąsiedzi
def sec_neighbors():
    md("Udział OZE liczony tą samą metodą dla wszystkich krajów (kategorie źródeł Energy-Charts), w tym samym oknie czasowym co analiza Polski. "
       "Ceny z odpowiednich stref cenowych: DE-LU, DK1, CZ.")
    df = A.neighbors_summary(C.neigh, C.cur, C.end, C.days)
    src = {k: v for k, v in C.meta.get("sources", {}).items() if any(n in k for n in ("Niemcy", "Dania", "Czechy"))}
    for k, v in src.items():
        if v.get("status") in ("unavailable", "partial") and v.get("error"):
            komunikat(f"<b>{k}:</b> {'dane niedostępne' if v['status'] == 'unavailable' else 'dane niepełne'}. {v['error']}", "warn")
    if df.empty or len(df) < 2:
        komunikat("Brak danych o krajach sąsiednich w wybranym okresie (archiwum uzupełnia się z każdym uruchomieniem automatyzacji).", "info")
        if df.empty:
            return
    t = df[["Kraj", "oze", "cena", "roznica_cena", "kompletnosc"]].copy()
    t["kompletnosc"] = t["kompletnosc"] * 100
    t.loc[t["Kraj"] == "Polska", "roznica_cena"] = np.nan
    t = t.rename(columns={"oze": "Udział OZE [%]", "cena": "Średnia cena RDN [EUR/MWh]", "roznica_cena": "Różnica ceny vs Polska [EUR/MWh]", "kompletnosc": "Kompletność danych [%]"}).set_index("Kraj")
    md(md_table(t, {"Udział OZE [%]": (1, False), "Średnia cena RDN [EUR/MWh]": (1, False), "Różnica ceny vs Polska [EUR/MWh]": (1, True), "Kompletność danych [%]": (0, False)}))
    fig = make_subplots(rows=1, cols=2, subplot_titles=("Średni udział OZE [%]", "Średnia cena RDN [EUR/MWh]"))
    fig.add_trace(go.Bar(x=df["Kraj"], y=df["oze"], marker_color=COL_OZE, text=[f"{pl(v)}%" for v in df["oze"]], textposition="outside", cliponaxis=False, showlegend=False), row=1, col=1)
    fig.add_trace(go.Bar(x=df["Kraj"], y=df["cena"], marker_color=COL_CENA, text=[pl(v, 0) for v in df["cena"]], textposition="outside", cliponaxis=False, showlegend=False), row=1, col=2)
    fig.update_yaxes(range=[0, max(df["oze"].max(), 1) * 1.2], row=1, col=1)
    fig.update_yaxes(range=[min(0, df["cena"].min() * 1.2), max(df["cena"].max(), 1) * 1.2], row=1, col=2)
    style(fig, f"Porównanie krajów ({C.label})", legend_below=False)
    fig.update_layout(hovermode="closest")
    show(fig, "sasiedzi_oze_cena")
    fig = go.Figure()
    for k in KATEGORIE_ALL:
        if k in df and df[k].fillna(0).sum() > 0:
            fig.add_trace(go.Bar(
                y=df["Kraj"],
                x=df[k],
                name=k,
                orientation="h",
                marker_color=pal(k),
                text=[f"{pl(v, 0)}%" if pd.notna(v) and v >= 4 else "" for v in df[k]],
                textposition="inside",
                insidetextanchor="middle",
            ))
    style(fig, "Struktura miksu energetycznego [% produkcji]", "Udział w produkcji [%]", legend_below=False, height=360)
    fig.update_layout(
        barmode="stack",
        hovermode="closest",
        legend=dict(orientation="h", yanchor="bottom", y=1.03, xanchor="left", x=0, traceorder="normal"),
        margin=dict(t=105, b=50, l=70, r=20),
    )
    fig.update_xaxes(range=[0, 100])
    fig.update_yaxes(autorange="reversed")
    show(fig, "sasiedzi_miks")


# ---------------------------------------------------------------- 12 miesięcy: sezonowość i zmiany m/m
def sec_seasonality():
    mon = A.monthly(C.d_all)
    mon = mon[mon["kompletnosc"] >= 0.5]
    if len(mon) < 2:
        komunikat("Za mało miesięcy z danymi, aby pokazać sezonowość.", "warn")
        return
    mon["etyk"] = mon["ym"].map(lambda s: f"{MIESIACE[int(s[5:]) - 1]} {s[:4]}")
    fig = go.Figure()
    for kol, nazwa, col in [("oze", "OZE ogółem", COL_OZE), ("wiatr", "Wiatr", pal("Wiatr")), ("pv", "Fotowoltaika", pal("Fotowoltaika")), ("wegiel", "Węgiel", pal("Węgiel"))]:
        fig.add_trace(go.Scatter(x=mon["etyk"], y=mon[kol], name=nazwa, mode="lines+markers", line=dict(color=col, width=2.5)))
    style(fig, "Udział w produkcji według miesięcy [%] (miesiące z kompletnością ≥ 50%)", "Miesiąc", "Udział w produkcji [%]")
    show(fig, "sezonowosc_udzialy")
    neg = mon.assign(zm_oze=mon["oze"].diff(), zm_cena=mon["cena"].pct_change() * 100)
    t = neg[["etyk", "godz", "kompletnosc", "oze", "zm_oze", "cena", "zm_cena", "wegiel", "pv", "wiatr"]].copy()
    t["kompletnosc"] = t["kompletnosc"] * 100
    t.columns = ["Miesiąc", "Godziny z danymi", "Kompletność [%]", "Udział OZE [%]", "Zmiana m/m [pkt proc.]", "Cena [EUR/MWh]", "Zmiana ceny m/m [%]", "Węgiel [%]", "Fotowoltaika [%]", "Wiatr [%]"]
    t = t.set_index("Miesiąc")
    md("### Zmiany miesiąc do miesiąca\n\n" + md_table(t, {"Godziny z danymi": (0, False), "Kompletność [%]": (0, False), "Zmiana m/m [pkt proc.]": (1, True),
                                                          "Cena [EUR/MWh]": (0, False), "Zmiana ceny m/m [%]": (0, True)}))
    sc = A.season_compare(mon, 0.8)
    md("### Lato i zima")
    if sc is None:
        md("Do porównania sezonów potrzebne są kompletne (≥80% godzin) miesiące letnie (VI–VIII) i zimowe (XII–II). W archiwum nie ma jeszcze takich danych.")
    else:
        tab, (nl, nz) = sc
        tab.index.name = "Wskaźnik"
        md(md_table(tab, {c: (1, False) for c in tab.columns}) + f"\n\nŚrednie z {nl} miesięcy letnich i {nz} zimowych o kompletności ≥80%. "
           "Archiwum obejmuje na razie krótką historię, więc wykresy roczne i porównania wieloletnie pojawią się po zgromadzeniu danych z kolejnych lat.")


# ---------------------------------------------------------------- strona „Jakość danych”
def sec_quality(data_dir=DATA_DIR):
    meta = json.loads((data_dir / "meta.json").read_text(encoding="utf-8")) if (data_dir / "meta.json").exists() else {"sources": {}}
    etyk = {"ok": '<span class="st ok">poprawnie pobrane</span>', "partial": '<span class="st partial">częściowo dostępne</span>',
            "unavailable": '<span class="st bad">niedostępne</span>'}
    if not meta.get("sources"):
        komunikat("Brak informacji o statusie źródeł (jeszcze nie uruchomiono <code>scripts/update_data.py</code>).", "warn")
        return
    rows = []
    for k, v in meta["sources"].items():
        ld = pd.Timestamp(v["last_data_utc"]).tz_localize("UTC") if v.get("last_data_utc") and "T" not in str(v["last_data_utc"])[:0] and pd.Timestamp(v["last_data_utc"]).tzinfo is None else (pd.Timestamp(v["last_data_utc"]) if v.get("last_data_utc") else None)
        lo = pd.Timestamp(v["last_ok_utc"]) if v.get("last_ok_utc") else None
        rows.append(f"<tr><td>{k}</td><td>{etyk.get(v.get('status'), v.get('status'))}</td>"
                    f"<td>{lo.tz_convert(TZ_LOCAL).strftime('%d.%m.%Y %H:%M') if lo is not None else '–'}</td>"
                    f"<td>{ld.tz_convert(TZ_LOCAL).strftime('%d.%m.%Y %H:%M') if ld is not None else '–'}</td>"
                    f"<td class='num'>{v.get('rows', '–')}</td><td class='num'>{pl(v['completeness_7d'] * 100, 0) + '%' if v.get('completeness_7d') is not None else '–'}</td>"
                    f"<td>{(v.get('error') or v.get('note') or '')[:300]}</td></tr>")
    html("<div class='tbl-wrap'><table class='status'><thead><tr><th>Źródło</th><th>Status</th><th>Ostatnie udane pobranie</th><th>Ostatnia godzina z danymi</th>"
         "<th>Obserwacje</th><th>Kompletność 7 dni</th><th>Komunikat</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>")
    md("Statusy: **poprawnie pobrane**: ostatnie pobranie udane i ≥95% godzin z ostatnich 7 dni; **częściowo dostępne**: są dane, ale niepełne lub pobranie się nie udało; "
       "**niedostępne**: brak danych lub dane starsze niż 48 godzin. Gdy źródło jest niedostępne, raport korzysta z archiwum i nie przedstawia starych danych jako aktualnych "
       "(nad raportem pojawia się ostrzeżenie).")
    lic = meta.get("price_license")
    md(f"**Licencja cen RDN (pole `license` z API Energy-Charts, strefa PL):** {lic if lic else 'nie udało się ustalić'}. "
       "Ceny z większości stref są udostępniane wyłącznie do użytku prywatnego i wewnętrznego, a publikacja wymaga potwierdzenia warunków licencji; dopóki licencja nie jest potwierdzona jako otwarta (CC BY), "
       "kolumna cen jest pomijana w eksportach CSV.")
    runs = data_dir / "runs.csv"
    if runs.exists():
        r = pd.read_csv(runs).tail(15).iloc[::-1]
        r["run_utc"] = pd.to_datetime(r["run_utc"]).dt.tz_convert(TZ_LOCAL).dt.strftime("%d.%m.%Y %H:%M")
        nazwy = {"run_utc": "run_utc", "power_rows_added": "Nowe godziny: produkcja", "price_rows_added": "Nowe godziny: ceny",
                 "weather_rows_added": "Nowe godziny: pogoda"}
        r.columns = [nazwy.get(c, c.replace("status: ", "")) for c in r.columns]
        md("### Historia ostatnich uruchomień\n\n" + md_table(r.set_index("run_utc").rename_axis("Uruchomienie").fillna("–"), {c: (0, False) for c in r.columns}))
    raw = AR.read_hourly(data_dir / "hourly_pl.csv")
    if not raw.empty:
        d = A.prepare(raw)
        mm = d.assign(ym=d["timestamp_pl"].dt.strftime("%Y-%m")).groupby("ym").apply(
            lambda g: pd.Series({"Produkcja [%]": g["OZE_Share_Pct"].notna().mean() * 100, "Ceny [%]": g["price_eur_mwh"].notna().mean() * 100,
                                  "Pogoda [%]": g["wind_mean_kmh"].notna().mean() * 100}), include_groups=False)
        mm.index.name = "Miesiąc"
        md("### Kompletność archiwum według miesięcy (odsetek godzin z danymi w obecnych w archiwum godzinach)\n\n" + md_table(mm.tail(14), {c: (0, False) for c in mm.columns}))

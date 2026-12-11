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

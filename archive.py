"""Archiwum godzinowe (CSV), wykrywanie luk, walidacja kompletności i statusy źródeł."""
import json
from datetime import timedelta

import pandas as pd

from .config import CHUNK_DAYS, DATA_DIR

HOURLY_PL = DATA_DIR / "hourly_pl.csv"
HOURLY_NEIGH = DATA_DIR / "hourly_neighbors.csv"
INSTALLED_PL = DATA_DIR / "installed_power_pl.csv"
META = DATA_DIR / "meta.json"
RUNS = DATA_DIR / "runs.csv"


def read_hourly(path):
    """Wczytuje archiwum. Indeks: UTC, jednoznaczny także w dniach zmiany czasu (czas lokalny liczymy dopiero w analizie)."""
    if not path.exists():
        return pd.DataFrame()
    d = pd.read_csv(path)
    d["timestamp_utc"] = pd.to_datetime(d["timestamp_utc"], utc=True)
    return d.set_index("timestamp_utc").sort_index()


def write_hourly(df, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    df.sort_index().to_csv(path, index_label="timestamp_utc", date_format="%Y-%m-%dT%H:%M:%SZ", float_format="%.3f")


def merge(old, new):
    """Łączy archiwum z nowymi danymi bez duplikatów: nowe wartości mają pierwszeństwo, a luki w nowych uzupełniają stare."""
    if old is None or old.empty:
        out = new.copy()
    elif new is None or new.empty:
        out = old.copy()
    else:
        out = new.combine_first(old)
    out = out[~out.index.duplicated(keep="last")].sort_index()
    return out


def have_hours(df, cols):
    """Godziny, dla których istnieje choć jedna wartość z podanych kolumn."""
    cols = [c for c in cols if c in df.columns]
    if df.empty or not cols:
        return pd.DatetimeIndex([], tz="UTC")
    return df.index[df[cols].notna().any(axis=1)]


def missing_windows(have, start, end, min_gap_hours=24, chunk_days=CHUNK_DAYS):
    """Okna czasowe do pobrania: ciągłe luki w [start, end) dłuższe niż `min_gap_hours`, podzielone na części, od najnowszych."""
    grid = pd.date_range(pd.Timestamp(start).floor("h"), pd.Timestamp(end).floor("h"), freq="h", inclusive="left", tz="UTC")
    miss = grid.difference(have)
    if len(miss) == 0:
        return []
    runs, run_start, prev = [], miss[0], miss[0]
    for t in miss[1:]:
        if t - prev > pd.Timedelta(hours=1):
            runs.append((run_start, prev + pd.Timedelta(hours=1)))
            run_start = t
        prev = t
    runs.append((run_start, prev + pd.Timedelta(hours=1)))
    out = []
    for s, e in runs:
        if (e - s) < pd.Timedelta(hours=min_gap_hours):
            continue
        cursor = e
        while cursor > s:
            cs = max(s, cursor - timedelta(days=chunk_days))
            out.append((cs.to_pydatetime(), cursor.to_pydatetime()))
            cursor = cs
    return sorted(out, key=lambda w: w[1], reverse=True)


def completeness(df, cols, start, end):
    """Odsetek godzin z danymi w [start, end) (0..1)."""
    grid = pd.date_range(pd.Timestamp(start).floor("h"), pd.Timestamp(end).floor("h"), freq="h", inclusive="left", tz="UTC")
    if len(grid) == 0:
        return 0.0
    return len(have_hours(df, cols).intersection(grid)) / len(grid)


def assess_status(fetch_ok, error, have, now):
    """Status źródła: 'ok' | 'partial' | 'unavailable' oraz metryki pomocnicze."""
    now = pd.Timestamp(now)
    comp7 = completeness(pd.DataFrame(index=have, data={"x": 1}), ["x"], now - pd.Timedelta(days=7), now)
    last = have.max() if len(have) else None
    stale = last is None or (now - last) > pd.Timedelta(hours=48)
    if len(have) == 0:
        status = "unavailable"
    elif fetch_ok and comp7 >= 0.95:
        status = "ok"
    elif stale and not fetch_ok:
        status = "unavailable"
    else:
        status = "partial"
    return {"status": status, "rows": int(len(have)), "last_data_utc": None if last is None else last.isoformat(),
            "completeness_7d": round(comp7, 3), "error": error}


def load_meta():
    if META.exists():
        return json.loads(META.read_text(encoding="utf-8"))
    return {"sources": {}}


def save_meta(meta):
    META.parent.mkdir(parents=True, exist_ok=True)
    META.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def append_run(row, keep=300):
    """Dopisuje wpis do historii uruchomień (data/runs.csv)."""
    new = pd.DataFrame([row])
    if RUNS.exists():
        new = pd.concat([pd.read_csv(RUNS), new], ignore_index=True)
    new.tail(keep).to_csv(RUNS, index=False)

"""SYNTETYCZNE dane wyłącznie do testów automatycznych i lokalnego podglądu układu. Nigdy nie trafiają do data/."""
import json
from pathlib import Path

import numpy as np
import pandas as pd


def make_pl(end, days=400, seed=0, gaps=True):
    rng = np.random.default_rng(seed)
    idx = pd.date_range(end=end, periods=days * 24, freq="h", tz="UTC")
    loc = idx.tz_convert("Europe/Warsaw")
    h, doy = loc.hour.values, loc.dayofyear.values
    season = np.cos((doy - 15) / 365 * 2 * np.pi)                      # 1 zimą, -1 latem
    sun = np.clip(np.sin((h - 6) / 12 * np.pi), 0, None) * (0.6 - 0.4 * season)
    solar = 9000 * sun * rng.uniform(0.5, 1, len(idx))
    wind_speed = np.clip(22 + 8 * season + np.cumsum(rng.normal(0, 1.2, len(idx))) % 20 - 10, 2, 60)
    wind = np.clip(wind_speed ** 2.2 * 4.5 + rng.normal(0, 300, len(idx)), 0, 9000)
    load = 17000 + 2500 * season + 2800 * np.sin((h - 9) / 24 * 2 * np.pi) - 1200 * (loc.dayofweek.values >= 5) + rng.normal(0, 400, len(idx))
    res = load - solar - wind
    coal = np.clip(res * 0.75, 3000, None)
    gas = np.clip(res * 0.18, 300, None)
    price = np.clip(40 + 0.026 * (res - 8000) + rng.normal(0, 25, len(idx)) - 60 * (solar > 6000), -40, 900)
    d = pd.DataFrame({
        "Fossil hard coal": coal * 0.7, "Fossil brown coal/lignite": coal * 0.3, "Fossil gas": gas,
        "Wind onshore": wind, "Solar": solar, "Biomass": 400 + rng.normal(0, 20, len(idx)),
        "Hydro Run-of-river and poundage": 150 + rng.normal(0, 10, len(idx)), "Other renewables": 60 + rng.normal(0, 3, len(idx)),
        "Load": load, "price_eur_mwh": price,
        "wind_slupsk_kmh": wind_speed * 1.1, "wind_mean_kmh": wind_speed,
        "solar_mean_wm2": sun * 800, "temp_mean_c": 9 - 12 * season + rng.normal(0, 2, len(idx)),
        "weather_source": "open-meteo:archive", "fetched_at_utc": idx[-1].isoformat(),
    }, index=idx)
    d.index.name = "timestamp_utc"
    if gaps:
        d.iloc[1000:1030, :9] = np.nan                                   # luka w produkcji
        d.iloc[3000:3010, d.columns.get_loc("price_eur_mwh")] = np.nan  # luka w cenach
    return d


def make_neighbors(end, days=60, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.date_range(end=end, periods=days * 24, freq="h", tz="UTC")
    parts = []
    for name, oze in [("Niemcy", 0.45), ("Czechy", 0.15)]:     # Dania celowo pominięta (symulacja 404)
        tot = 40000
        d = pd.DataFrame({"Wiatr": tot * oze * 0.5 * rng.uniform(0.3, 1.3, len(idx)), "Fotowoltaika": tot * oze * 0.3 * rng.uniform(0, 1, len(idx)),
                          "Biomasa": 3000.0, "Woda": 2000.0, "Inne OZE": 100.0, "Węgiel": tot * (0.4 - oze * 0.5), "Gaz": 5000.0,
                          "Jądrowa": 0.0 if name == "Niemcy" else 3000.0, "Inne konwencjonalne": 300.0,
                          "price_eur_mwh": 90 + rng.normal(0, 30, len(idx)), "country": name, "fetched_at_utc": idx[-1].isoformat()}, index=idx)
        parts.append(d)
    out = pd.concat(parts)
    out.index.name = "timestamp_utc"
    return out


def write_all(dirpath, end=None):
    dirpath = Path(dirpath)
    dirpath.mkdir(parents=True, exist_ok=True)
    end = end or pd.Timestamp.now(tz="UTC").floor("h")
    pl = make_pl(end)
    pl.to_csv(dirpath / "hourly_pl.csv", index_label="timestamp_utc", date_format="%Y-%m-%dT%H:%M:%SZ")
    make_neighbors(end).to_csv(dirpath / "hourly_neighbors.csv", index_label="timestamp_utc", date_format="%Y-%m-%dT%H:%M:%SZ")
    pd.DataFrame({"wind_onshore_mw": {2023: 9500.0, 2024: 10100.0, 2025: 10600.0}, "solar_mw": {2023: 17000.0, 2024: 21500.0, 2025: 25500.0}}).rename_axis("rok").to_csv(dirpath / "installed_power_pl.csv")
    meta = {"updated_utc": end.isoformat(), "price_license": None, "sources": {
        "Energy-Charts: produkcja PL": {"status": "ok", "rows": 9000, "last_data_utc": end.isoformat(), "last_ok_utc": end.isoformat(), "completeness_7d": 1.0, "error": None},
        "Energy-Charts: ceny RDN PL": {"status": "partial", "rows": 8900, "last_data_utc": end.isoformat(), "last_ok_utc": end.isoformat(), "completeness_7d": 0.9, "error": None},
        "Energy-Charts: produkcja Dania": {"status": "unavailable", "rows": 0, "last_data_utc": None, "last_ok_utc": None, "completeness_7d": 0.0,
                                           "error": "HTTP 404 (brak danych dla żądanych parametrów)"}}}
    (dirpath / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    pd.DataFrame([{"run_utc": end.isoformat(), "power_rows_added": 100, "status: Energy-Charts: produkcja PL": "ok"}]).to_csv(dirpath / "runs.csv", index=False)
    return dirpath

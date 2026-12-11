"""Test przepływu aktualizacji danych na sztucznym API: brak duplikatów, obsługa 404 (Dania), idempotentność."""
import numpy as np
import pandas as pd
import pytest
import requests

import update_data
from oze import archive as AR
from oze import fetch as F


class FakeResp:
    def __init__(self, status, data=None, text=""):
        self.status_code, self._d, self.text, self.headers, self.url = status, data, text, {}, "http://fake"
    def json(self): return self._d
    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def fake_get(url, params=None, timeout=None):
    rng = np.random.default_rng(0)
    if url.endswith("/v2/price"):
        return FakeResp(200, {"license": "CC BY 4.0"})
    if url.endswith("public_power") or url.endswith("/price"):
        if params.get("country") == "dk":
            return FakeResp(404, text="No data for country dk")
        t0, t1 = int(pd.Timestamp(params["start"]).timestamp()), int(pd.Timestamp(params["end"]).timestamp())
        ts = list(range(t0, t1, 900 if "public_power" in url else 3600))
        if url.endswith("/price"):
            return FakeResp(200, {"unix_seconds": ts, "price": [100.0 + (i % 7) for i in range(len(ts))], "unit": "EUR / MWh"})
        n = len(ts)
        types = [("Fossil hard coal", 8000.0), ("Fossil brown coal/lignite", 3000.0), ("Fossil gas", 2000.0), ("Wind onshore", 3000.0),
                 ("Solar", 500.0), ("Biomass", 300.0), ("Load", 18000.0), ("Residual load", 14000.0), ("Renewable share of load", 20.0)]
        return FakeResp(200, {"unix_seconds": ts, "production_types": [{"name": a, "data": [b + rng.normal(0, 5)] * n} for a, b in types]})
    if url.endswith("installed_power"):
        return FakeResp(200, {"time": ["2024", "2025"], "production_types": [{"name": "Wind onshore", "data": [9.5, 10.1]}, {"name": "Solar gross", "data": [18.0, 22.0]}]})
    if "open-meteo" in url:
        s, e = pd.Timestamp(params["start_date"]), pd.Timestamp(params["end_date"]) + pd.Timedelta(hours=23)
        times = pd.date_range(s, e, freq="h")
        h = {"time": [t.strftime("%Y-%m-%dT%H:%M") for t in times], "wind_speed_100m": [20.0] * len(times),
             "shortwave_radiation": [100.0] * len(times), "temperature_2m": [5.0] * len(times)}
        return FakeResp(200, [{"hourly": h} for _ in params["latitude"]])
    raise AssertionError(url)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(requests, "get", fake_get)
    fast = lambda: F.RateLimiter(1e9, 10**6)
    for k in list(F.LIMITERS):
        monkeypatch.setitem(F.LIMITERS, k, fast())
    for name, fn in [("HOURLY_PL", "hourly_pl.csv"), ("HOURLY_NEIGH", "hourly_neighbors.csv"), ("INSTALLED_PL", "installed_power_pl.csv"),
                     ("META", "meta.json"), ("RUNS", "runs.csv")]:
        monkeypatch.setattr(AR, name, tmp_path / fn)
    monkeypatch.setattr("sys.argv", ["update_data.py", "--max-requests", "30"])
    return tmp_path


def test_update_builds_archive_without_duplicates_and_reports_denmark_404(env):
    update_data.main()
    pl = AR.read_hourly(AR.HOURLY_PL)
    assert not pl.empty and pl.index.is_unique and "Residual load" not in pl.columns and "Renewable share of load" not in pl.columns
    meta = AR.load_meta()
    assert meta["sources"]["Energy-Charts: produkcja PL"]["status"] in ("ok", "partial")
    dk = meta["sources"]["Energy-Charts: produkcja Dania"]
    assert dk["status"] == "unavailable" and "404" in dk["error"]
    assert meta["sources"]["Energy-Charts: produkcja Niemcy"]["rows"] > 0           # awaria Danii nie zatrzymała reszty
    assert "CC BY" in meta["price_license"]
    assert (AR.INSTALLED_PL).exists() and AR.RUNS.exists()


def test_second_run_is_idempotent(env, monkeypatch):
    update_data.main()
    first = AR.read_hourly(AR.HOURLY_PL)
    monkeypatch.setattr("sys.argv", ["update_data.py", "--max-requests", "30"])
    update_data.main()
    second = AR.read_hourly(AR.HOURLY_PL)
    assert second.index.is_unique and len(second) >= len(first)
    assert (second.index[:len(first)] == first.index).all()
    assert len(pd.read_csv(AR.RUNS)) == 2                                            # historia uruchomień rośnie

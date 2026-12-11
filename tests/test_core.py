"""Testy jednostkowe: archiwum, limity API, okna czasowe, wskaźniki, statystyki. Dane są syntetyczne (tests/synthetic.py)."""
import numpy as np
import pandas as pd
import pytest
import requests

import synthetic
from oze import analysis as A
from oze import archive as AR
from oze import fetch as F


def idx(start, n):
    return pd.date_range(start, periods=n, freq="h", tz="UTC")


# ---------- archiwum
def test_merge_dedupes_and_prefers_new_values():
    old = pd.DataFrame({"a": [1.0, 2.0, 3.0]}, index=idx("2026-01-01", 3))
    new = pd.DataFrame({"a": [20.0, 30.0, 40.0]}, index=idx("2026-01-01 01:00", 3))
    out = AR.merge(old, new)
    assert out.index.is_unique and len(out) == 4
    assert out["a"].tolist() == [1.0, 20.0, 30.0, 40.0]


def test_merge_keeps_old_value_when_new_is_missing():
    old = pd.DataFrame({"a": [1.0], "b": [5.0]}, index=idx("2026-01-01", 1))
    new = pd.DataFrame({"a": [2.0], "b": [np.nan]}, index=idx("2026-01-01", 1))
    out = AR.merge(old, new)
    assert out["a"].iloc[0] == 2.0 and out["b"].iloc[0] == 5.0


def test_missing_windows_finds_gap_and_chunks_it():
    have = idx("2026-01-01", 24 * 10).delete(slice(48, 24 * 6))      # luka w środku
    w = AR.missing_windows(have, "2026-01-01", "2026-01-11", min_gap_hours=24, chunk_days=2)
    assert w and all(e > s for s, e in w)
    assert sum((e - s).total_seconds() / 3600 for s, e in w) == 24 * 4
    assert w[0][1] > w[-1][1]                                       # od najnowszych


def test_missing_windows_ignores_short_gaps():
    have = idx("2026-01-01", 100).delete(slice(10, 15))
    assert AR.missing_windows(have, "2026-01-01", "2026-01-05", min_gap_hours=24) == []


def test_status_assessment():
    now = pd.Timestamp("2026-06-10 12:00", tz="UTC")
    full = pd.date_range(now - pd.Timedelta(days=10), now, freq="h", inclusive="left")
    assert AR.assess_status(True, None, full, now)["status"] == "ok"
    assert AR.assess_status(False, "HTTP 500", full, now)["status"] == "partial"        # dane świeże, ale pobranie nieudane
    old = pd.date_range(now - pd.Timedelta(days=20), now - pd.Timedelta(days=10), freq="h")
    assert AR.assess_status(False, "HTTP 404", old, now)["status"] == "unavailable"
    assert AR.assess_status(False, "x", pd.DatetimeIndex([], tz="UTC"), now)["status"] == "unavailable"


# ---------- strefy czasowe i okna
def test_window_has_exact_length_across_dst_change():
    d = pd.DataFrame({"x": 1.0}, index=idx("2026-03-20", 24 * 20))        # obejmuje zmianę czasu 29.03.2026
    end = d.index[-1]
    assert len(A.window(d, end, 7)) == 7 * 24
    assert len(A.window(d, end, 7, offset=1)) == 7 * 24


def test_local_time_conversion_handles_dst():
    raw = synthetic.make_pl(pd.Timestamp("2026-04-05", tz="UTC"), days=30, gaps=False)
    d = A.prepare(raw)
    assert d.index.is_unique
    local = d["timestamp_pl"]
    assert (local.dt.strftime("%z") == "+0100").any() and (local.dt.strftime("%z") == "+0200").any()
    dst_day = d[d["timestamp_pl"].dt.strftime("%Y-%m-%d") == "2026-03-29"]
    assert len(dst_day) == 23                                              # dzień z przejściem na czas letni ma 23 godziny


# ---------- limiter i HTTP
def test_rate_limiter_enforces_rate_after_burst():
    t = {"now": 0.0}
    slept = []
    def clock(): return t["now"]
    def sleep(s):
        slept.append(s); t["now"] += s
    rl = F.RateLimiter(rate_per_min=2, burst=2, clock=clock, sleep=sleep)
    for _ in range(4):
        rl.wait()
    assert len(slept) == 2 and all(abs(s - 30) < 1e-6 for s in slept)      # po wyczerpaniu burstu: 1 zapytanie / 30 s


class Resp:
    def __init__(self, status=200, data=None, headers=None, text=""):
        self.status_code, self._d, self.headers, self.text, self.url = status, data, headers or {}, text, "http://x"
    def json(self): return self._d
    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


class Seq:
    def __init__(self, *resps): self.resps = list(resps); self.calls = 0
    def get(self, *a, **k):
        self.calls += 1
        r = self.resps.pop(0)
        if isinstance(r, Exception): raise r
        return r


def test_http_get_retries_429_then_succeeds():
    s = Seq(Resp(429, headers={"Retry-After": "1"}), Resp(200, {"ok": 1}))
    assert F.http_get("http://x", {}, session=s, sleep=lambda x: None) == {"ok": 1} and s.calls == 2


def test_http_get_404_raises_not_found_with_body():
    with pytest.raises(F.ApiNotFound) as e:
        F.http_get("http://x", {}, session=Seq(Resp(404, text="no data for DK")), sleep=lambda x: None)
    assert "no data for DK" in str(e.value)


def test_http_get_gives_up_after_retries_on_5xx():
    with pytest.raises(F.ApiError):
        F.http_get("http://x", {}, retries=2, session=Seq(Resp(503), Resp(503)), sleep=lambda x: None)


# ---------- wskaźniki
def test_capacity_factor_formula():
    # 100 MW produkcji przez 48 h przy 400 MW mocy z końca poprzedniego roku => CF = 25%
    ix = idx("2026-02-01", 48)
    w = pd.DataFrame({"Wind_MW": 100.0, "timestamp_pl": ix.tz_convert("Europe/Warsaw")}, index=ix)
    cf = A.cf_value(w, {"wind_onshore_mw": {2025: 400.0}}, "Wind_MW", "wind_onshore_mw")
    assert cf == pytest.approx(0.25)


def test_capacity_factor_is_nan_without_installed_power_for_the_year():
    ix = idx("2026-02-01", 48)
    w = pd.DataFrame({"Wind_MW": 100.0, "timestamp_pl": ix.tz_convert("Europe/Warsaw")}, index=ix)
    assert np.isnan(A.cf_value(w, {"wind_onshore_mw": {2023: 400.0}}, "Wind_MW", "wind_onshore_mw"))
    assert np.isnan(A.cf_value(w, None, "Wind_MW", "wind_onshore_mw"))


def test_oze_share_excludes_non_generation_series():
    ix = idx("2026-01-01", 5)
    raw = pd.DataFrame({"Fossil hard coal": 6000.0, "Wind onshore": 2000.0, "Solar": 2000.0, "Load": 20000.0,
                        "Residual load": 16000.0, "Renewable share of load": 20.0, "price_eur_mwh": 100.0}, index=ix)
    d = A.prepare(raw)
    assert d["OZE_Share_Pct"].iloc[0] == pytest.approx(40.0)               # (2000+2000)/10000, bez Load/Residual/Share


def test_negative_price_streak_and_counts():
    ix = idx("2026-01-01", 10)
    p = [10, -1, -2, -3, 5, -1, 4, 4, 4, 4]
    d = pd.DataFrame({"price_eur_mwh": p}, index=ix)
    d["timestamp_pl"], d["hour"], d["dow"] = ix.tz_convert("Europe/Warsaw"), ix.tz_convert("Europe/Warsaw").hour, ix.tz_convert("Europe/Warsaw").dayofweek
    n = A.negative_prices(d)
    assert n["n_neg"] == 4 and n["streak"] == 3 and n["n_low"] == 10 and n["min_price"] == -3


def test_negative_streak_is_broken_by_missing_data():
    ix = idx("2026-01-01", 6)
    d = pd.DataFrame({"price_eur_mwh": [-1, -1, np.nan, -1, -1, 5.0]}, index=ix)
    d["timestamp_pl"], d["hour"], d["dow"] = ix.tz_convert("Europe/Warsaw"), ix.tz_convert("Europe/Warsaw").hour, ix.tz_convert("Europe/Warsaw").dayofweek
    assert A.negative_prices(d)["streak"] == 2


def test_pl_number_format():
    assert A.pl(3.14159, 2) == "3,14" and A.pl(-0.04, 1) == "0,0" and A.pl(-2.5, 1, True) == "−2,5" and A.pl(float("nan")) == "brak danych"


def test_models_and_diagnostics_run_and_have_expected_sign():
    d = A.prepare(synthetic.make_pl(pd.Timestamp("2026-06-01", tz="UTC"), days=60, gaps=False))
    m = A.fit_models(d)
    assert set(m) == set(A.MODELE) and m["M3: udział OZE + zapotrzebowanie"]["tab"].loc[A.ETYKIETY["OZE_Share_Pct"], "Współczynnik"] < 0
    dg = A.diagnostics(d)
    assert set(dg["tab"]["Test"].str.split(":").str[0]) >= {"Współliniowość", "Autokorelacja reszt", "Heteroskedastyczność"}


def test_insights_are_generated_from_data_and_grammatical():
    d = A.prepare(synthetic.make_pl(pd.Timestamp("2026-06-01", tz="UTC"), days=30, gaps=False))
    end = A.last_hour(d)
    cur, prev = A.window(d, end, 7), A.window(d, end, 7, offset=1)
    ins = A.insights(cur, prev, A.kpis(cur), A.kpis(prev), "poprzedniego okresu (7 dni)", "poprzednim okresie (7 dni)")
    assert 3 <= len(ins) <= 4
    txt = " ".join(i["tekst"] for i in ins)
    assert "poprzednim okresem" not in txt and A.pl(A.kpis(cur)["avg_oze"]) in txt

"""Pobieranie danych z Energy-Charts i Open-Meteo z limitem zapytań, ponawianiem i czytelnymi błędami."""
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

from .config import LOKALIZACJE, NIE_GENERACJA, kategoria

EC_BASE = "https://api.energy-charts.info"
OM_FORECAST = "https://api.open-meteo.com/v1/forecast"
OM_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"


class ApiError(RuntimeError):
    """Błąd pobierania danych z API."""


class ApiNotFound(ApiError):
    """HTTP 404: zwykle brak danych dla żądanego kraju/okresu."""


class RateLimiter:
    """Token bucket: `rate_per_min` zapytań na minutę, chwilowo do `burst` naraz.

    Energy-Charts dopuszcza 2 zapytania/min (price: burst 2, reszta: burst 4).
    """

    def __init__(self, rate_per_min=2.0, burst=4, clock=time.monotonic, sleep=time.sleep):
        self.rate, self.burst = rate_per_min, burst
        self.tokens, self.clock, self.sleep = float(burst), clock, sleep
        self.last = clock()

    def wait(self):
        now = self.clock()
        self.tokens = min(self.burst, self.tokens + (now - self.last) * self.rate / 60)
        self.last = now
        if self.tokens < 1:
            self.sleep((1 - self.tokens) * 60 / self.rate)
            self.last = self.clock()
            self.tokens = 1.0
        self.tokens -= 1


LIMITERS = {"public_power": RateLimiter(2, 4), "price": RateLimiter(2, 2), "installed_power": RateLimiter(2, 4)}


def http_get(url, params, limiter=None, retries=4, timeout=90, session=requests, sleep=time.sleep):
    """GET z ponawianiem (5xx, 429 z Retry-After, błędy sieci). 404 zgłaszane od razu z treścią odpowiedzi."""
    last = None
    for attempt in range(retries):
        if limiter:
            limiter.wait()
        try:
            r = session.get(url, params=params, timeout=timeout)
        except requests.RequestException as e:
            last = ApiError(f"błąd połączenia: {e}")
            sleep(2 ** attempt * 2)
            continue
        if r.status_code == 404:
            raise ApiNotFound(f"HTTP 404 (brak danych dla żądanych parametrów): {r.text[:200].strip()}")
        if r.status_code == 429:
            sleep(min(float(r.headers.get("Retry-After", 30)), 120))
            last = ApiError("HTTP 429 (przekroczony limit zapytań)")
            continue
        if r.status_code >= 500:
            last = ApiError(f"HTTP {r.status_code}")
            sleep(2 ** attempt * 2)
            continue
        try:
            r.raise_for_status()
            return r.json()
        except (requests.HTTPError, ValueError) as e:
            raise ApiError(f"nieprawidłowa odpowiedź: {e}")
    raise last or ApiError("nieznany błąd")


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _hourly(df):
    return df.set_index("timestamp").resample("1h").mean().dropna(how="all")


def fetch_power(country, start, end, session=requests):
    """Godzinowa produkcja [MW] wg typów źródeł + zapotrzebowanie (Load). Indeks: UTC."""
    res = http_get(f"{EC_BASE}/public_power", {"country": country, "start": iso(start), "end": iso(end)},
                   LIMITERS["public_power"], session=session)
    if "unix_seconds" not in res or not res.get("production_types"):
        raise ApiError("odpowiedź public_power nie zawiera produkcji")
    d = pd.DataFrame({"timestamp": pd.to_datetime(res["unix_seconds"], unit="s", utc=True)})
    for item in res["production_types"]:
        nazwa = item["name"]
        if nazwa == "Load" or kategoria(nazwa) is not None:
            d[nazwa] = pd.to_numeric(pd.Series(item["data"]), errors="coerce")
    d = d.dropna(axis=1, how="all")
    return _hourly(d)


def fetch_price(bzn, start, end, session=requests):
    """Godzinowa cena RDN. Zwraca (DataFrame[price_eur_mwh], jednostka)."""
    res = http_get(f"{EC_BASE}/price", {"bzn": bzn, "start": iso(start), "end": iso(end)},
                   LIMITERS["price"], session=session)
    if "unix_seconds" not in res or "price" not in res:
        raise ApiError("odpowiedź price ma nieoczekiwaną strukturę")
    d = pd.DataFrame({"timestamp": pd.to_datetime(res["unix_seconds"], unit="s", utc=True),
                      "price_eur_mwh": pd.to_numeric(pd.Series(res["price"]), errors="coerce")})
    return _hourly(d.dropna(subset=["price_eur_mwh"])), res.get("unit", "EUR/MWh")


def fetch_price_license(bzn, day, session=requests):
    """Pole `license` z endpointu v2/price (decyduje, czy ceny wolno publikować w eksporcie CSV)."""
    res = http_get(f"{EC_BASE}/v2/price", {"bzn": bzn, "start": day.strftime("%Y-%m-%d"),
                                            "end": day.strftime("%Y-%m-%d")},
                   LIMITERS["price"], session=session)
    return str(res.get("license", "")) or None


def fetch_installed(country="pl", session=requests):
    """Moc zainstalowana [MW] na koniec każdego roku (time_step=yearly; miesięczne tylko dla Niemiec)."""
    res = http_get(f"{EC_BASE}/installed_power",
                   {"country": country, "time_step": "yearly", "installation_decommission": "false"},
                   LIMITERS["installed_power"], session=session)
    if "time" not in res or not res.get("production_types"):
        raise ApiError("odpowiedź installed_power ma nieoczekiwaną strukturę")
    lata = [int(str(t)[:4]) for t in res["time"]]
    out = pd.DataFrame(index=pd.Index(lata, name="rok"))
    for item in res["production_types"]:
        l = item["name"].lower()
        klucz = "wind_onshore_mw" if l.startswith("wind onshore") else "solar_mw" if l.startswith("solar") else None
        if klucz and klucz not in out:
            vals = pd.to_numeric(pd.Series(item["data"], index=out.index), errors="coerce")
            # API podaje zwykle GW; wartości poniżej 1000 traktujemy jako GW
            out[klucz] = vals * 1000 if vals.max() < 1000 else vals
    if out.empty:
        raise ApiError("w installed_power nie znaleziono wiatru lądowego ani fotowoltaiki")
    return out


def fetch_weather(start, end, session=requests):
    """Pogoda z 6 lokalizacji. Dane starsze niż ~10 dni z reanalizy (archive), nowsze z prognozy (forecast)."""
    granica = (datetime.now(timezone.utc) - timedelta(days=10)).date()
    kawalki = []
    if start.date() < granica:
        kawalki.append((OM_ARCHIVE, "archive", start.date(), min(end.date(), granica - timedelta(days=1))))
    if end.date() >= granica:
        kawalki.append((OM_FORECAST, "forecast", max(start.date(), granica), end.date()))
    wyniki = []
    for url, zrodlo, s, e in kawalki:
        if s > e:
            continue
        res = http_get(url, {
            "latitude": [v[0] for v in LOKALIZACJE.values()], "longitude": [v[1] for v in LOKALIZACJE.values()],
            "hourly": ["wind_speed_100m", "shortwave_radiation", "temperature_2m"],
            "start_date": str(s), "end_date": str(e), "timezone": "UTC"}, session=session)
        if not (isinstance(res, list) and len(res) == len(LOKALIZACJE) and all("hourly" in x for x in res)):
            raise ApiError(f"Open-Meteo ({zrodlo}): nieoczekiwana struktura odpowiedzi")
        def macierz(klucz):
            return np.vstack([pd.Series(x["hourly"][klucz], dtype=float).to_numpy() for x in res])
        wiatr, slonce, temp = macierz("wind_speed_100m"), macierz("shortwave_radiation"), macierz("temperature_2m")
        d = pd.DataFrame({
            "timestamp": pd.to_datetime(res[0]["hourly"]["time"], utc=True),
            "wind_slupsk_kmh": wiatr[0], "wind_mean_kmh": np.nanmean(wiatr, axis=0),
            "solar_mean_wm2": np.nanmean(slonce, axis=0), "temp_mean_c": np.nanmean(temp, axis=0),
            "weather_source": f"open-meteo:{zrodlo}"})
        wyniki.append(d.set_index("timestamp"))
    if not wyniki:
        raise ApiError("brak okna czasowego do pobrania pogody")
    return pd.concat(wyniki).sort_index()


def date_chunks(start, end, days):
    """Dzieli przedział [start, end] na okna po maks. `days` dni (od najnowszego do najstarszego)."""
    out, cursor = [], end
    while cursor > start:
        s = max(start, cursor - timedelta(days=days))
        out.append((s, cursor))
        cursor = s
    return out

"""Aktualizuje archiwum danych godzinowych (Energy-Charts, Open-Meteo) i zapisuje status każdego źródła.

Uruchamiane przed renderowaniem raportu. Niepowodzenie jednego źródła nie zatrzymuje reszty:
raport korzysta z archiwum i pokazuje status/aktualność danych w zakładce „Jakość danych”.

Użycie:  python scripts/update_data.py [--max-requests 40] [--only pl,weather,neighbors,installed]
"""
import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from oze import archive as A  # noqa: E402
from oze import fetch as F  # noqa: E402
from oze.config import HISTORY_DAYS, INCREMENTAL_DAYS, KATEGORIE_ALL, KATEGORIE_OZE, KRAJE, NIE_GENERACJA, kategoria  # noqa: E402


class Budget:
    """Licznik zapytań do Energy-Charts na jedno uruchomienie (limit API: 2 zapytania/min)."""
    def __init__(self, n):
        self.left = n

    def take(self):
        if self.left <= 0:
            return False
        self.left -= 1
        return True


def log(msg):
    print(f"[{datetime.now(timezone.utc):%H:%M:%S}] {msg}", flush=True)


def windows_for(have, now, budget_hint=None):
    """Okno przyrostowe (ostatnie dni) + luki w historii do `HISTORY_DAYS` wstecz."""
    inc = (now - timedelta(days=INCREMENTAL_DAYS), now)
    target = now - timedelta(days=HISTORY_DAYS)
    gaps = A.missing_windows(have, target, inc[0])
    return [inc] + gaps


def sync(name, have_fn, fetch_fn, store, now, budget, meta, notes=None):
    """Pobiera okna dla jednego źródła, scala z archiwum i oblicza status. Zwraca (store, liczba nowych wierszy)."""
    before, err, ok, added = len(have_fn(store)), None, True, 0
    for i, (s, e) in enumerate(windows_for(have_fn(store), now)):
        if i > 0 and not budget.take():       # okno przyrostowe (i == 0) pobieramy zawsze, luki tylko w ramach budżetu
            log(f"{name}: wyczerpano budżet zapytań, kolejne luki w następnym uruchomieniu")
            break
        if i == 0:
            budget.take()
        try:
            log(f"{name}: pobieram {s:%Y-%m-%d} → {e:%Y-%m-%d}")
            new = fetch_fn(s, e)
            new = new.assign(fetched_at_utc=now.isoformat())
            store = A.merge(store, new)
        except F.ApiNotFound as ex:
            err, ok = str(ex), False
            log(f"{name}: {ex}")
            break                                # brak danych: nie próbujemy kolejnych (starszych) okien
        except Exception as ex:                  # noqa: BLE001
            err, ok = str(ex), False
            log(f"{name}: BŁĄD {ex}")
            if i == 0:
                break
    have = have_fn(store)
    added = len(have) - before
    meta["sources"][name] = {**A.assess_status(ok, err, have, now),
                              "last_ok_utc": now.isoformat() if ok else meta["sources"].get(name, {}).get("last_ok_utc"),
                              "rows_added_last_run": int(added), **(notes or {})}
    return store, added


def categorize(df):
    """Sprowadza surowe serie produkcji kraju do kategorii raportu (MW)."""
    out = pd.DataFrame(index=df.index)
    for kat in KATEGORIE_ALL:
        cols = [c for c in df.columns if c not in NIE_GENERACJA and kategoria(c) == kat]
        if cols:
            out[kat] = df[cols].sum(axis=1, min_count=1)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-requests", type=int, default=40, help="budżet zapytań do Energy-Charts na uruchomienie")
    ap.add_argument("--only", default="pl,weather,neighbors,installed")
    args = ap.parse_args()
    only = set(args.only.split(","))
    now = pd.Timestamp.now(tz="UTC").floor("h").to_pydatetime()
    budget, meta = Budget(args.max_requests), A.load_meta()
    meta["updated_utc"] = now.isoformat()
    run = {"run_utc": now.isoformat()}

    pl = A.read_hourly(A.HOURLY_PL)
    notes = {}

    if "pl" in only:
        pl, n = sync("Energy-Charts: produkcja PL", lambda d: A.have_hours(d, [c for c in d.columns if c not in NIE_GENERACJA]),
                     lambda s, e: F.fetch_power("pl", s, e), pl, now, budget, meta)
        run["power_rows_added"] = n
        pl, n = sync("Energy-Charts: ceny RDN PL", lambda d: A.have_hours(d, ["price_eur_mwh"]),
                     lambda s, e: F.fetch_price("PL", s, e)[0], pl, now, budget, meta)
        run["price_rows_added"] = n
        try:
            if budget.take():
                lic = F.fetch_price_license("PL", now - timedelta(days=2))
                meta["price_license"] = lic
                log(f"licencja cen PL: {lic}")
        except Exception as ex:                  # noqa: BLE001
            log(f"licencja cen: nie udało się ustalić ({ex})")
            meta.setdefault("price_license", None)

    if "weather" in only:
        pl, n = sync("Open-Meteo: pogoda (6 lokalizacji)", lambda d: A.have_hours(d, ["wind_mean_kmh"]),
                     lambda s, e: F.fetch_weather(s, e + timedelta(days=7)), pl, now, Budget(10**6), meta)
        run["weather_rows_added"] = n

    if ("pl" in only or "weather" in only) and not pl.empty:
        A.write_hourly(pl, A.HOURLY_PL)

    if "installed" in only:
        try:
            if budget.take():
                inst = F.fetch_installed("pl")
                inst.to_csv(A.INSTALLED_PL)
                meta["sources"]["Energy-Charts: moc zainstalowana PL"] = {
                    "status": "ok", "rows": int(len(inst)), "last_data_utc": f"{int(inst.index.max())}-12-31",
                    "last_ok_utc": now.isoformat(), "error": None,
                    "note": "dane roczne (stan na koniec roku); miesięczne tylko dla Niemiec"}
        except Exception as ex:                  # noqa: BLE001
            log(f"moc zainstalowana: {ex}")
            prev = meta["sources"].get("Energy-Charts: moc zainstalowana PL", {})
            meta["sources"]["Energy-Charts: moc zainstalowana PL"] = {**prev, "status": "unavailable" if not A.INSTALLED_PL.exists() else "partial", "error": str(ex)}

    if "neighbors" in only:
        neigh_all = A.read_hourly(A.HOURLY_NEIGH)
        parts = []
        for nazwa, (kod, bzn) in KRAJE.items():
            sub = neigh_all[neigh_all["country"] == nazwa].drop(columns="country") if not neigh_all.empty else pd.DataFrame()
            sub, _ = sync(f"Energy-Charts: produkcja {nazwa}", lambda d: A.have_hours(d, KATEGORIE_ALL),
                          lambda s, e, kod=kod: categorize(F.fetch_power(kod, s, e)), sub, now, budget, meta)
            sub, _ = sync(f"Energy-Charts: ceny RDN {nazwa}", lambda d: A.have_hours(d, ["price_eur_mwh"]),
                          lambda s, e, bzn=bzn: F.fetch_price(bzn, s, e)[0], sub, now, budget, meta)
            if not sub.empty:
                parts.append(sub.assign(country=nazwa))
        if parts:
            A.write_hourly(pd.concat(parts).sort_index(), A.HOURLY_NEIGH)

    A.save_meta(meta)
    for k, v in meta["sources"].items():
        run[f"status: {k}"] = v.get("status")
    A.append_run(run)
    log("Statusy źródeł: " + "; ".join(f"{k}={v.get('status')}" for k, v in meta["sources"].items()))
    if pl.empty and not A.HOURLY_PL.exists():
        log("Brak jakichkolwiek danych PL: raport nie może zostać zbudowany.")
        sys.exit(1)


if __name__ == "__main__":
    main()

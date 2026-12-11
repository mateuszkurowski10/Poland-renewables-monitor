"""Stałe konfiguracyjne: okresy analizy, paleta kolorów, lokalizacje pogodowe, współczynniki emisji."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
DOWNLOADS_DIR = ROOT / "downloads"
TZ_LOCAL = "Europe/Warsaw"

# Okresy analizy. Każdy ma własną stronę raportu (patrz _quarto.yml).
PERIODS = {
    "7d": {"days": 7, "label": "ostatnie 7 dni", "nazwa": "7 dni", "strona": "index.html"},
    "30d": {"days": 30, "label": "ostatnie 30 dni", "nazwa": "30 dni", "strona": "30-dni.html"},
    "90d": {"days": 90, "label": "ostatnie 90 dni", "nazwa": "90 dni", "strona": "90-dni.html"},
    "12m": {"days": 365, "label": "ostatnie 12 miesięcy", "nazwa": "12 miesięcy", "strona": "12-miesiecy.html"},
}
HISTORY_DAYS = 400          # docelowa głębokość archiwum godzinowego
INCREMENTAL_DAYS = 14       # tyle ostatnich dni pobieramy przy każdym uruchomieniu (korekty danych)
CHUNK_DAYS = 31             # maks. długość pojedynczego zapytania historycznego

# Jedna paleta w całym raporcie: ten sam kolor zawsze oznacza to samo.
KOLORY = {
    "Węgiel": "#4b5563", "Węgiel kamienny": "#4b5563", "Węgiel brunatny": "#92623a", "Gaz": "#e08a3c",
    "Jądrowa": "#9ca3af", "Inne konwencjonalne": "#d1d5db",
    "Wiatr": "#0d9488", "Fotowoltaika": "#f2c14e", "Biomasa": "#84cc16",
    "Woda": "#3b82f6", "Inne OZE": "#a78bfa",
}
COL_OZE = "#15803d"
COL_CENA = "#111827"
COL_EMISJE = "#7c3aed"
COL_TREND = "#dc2626"

# Lokalizacje pogodowe (średnia arytmetyczna, bez ważenia mocą instalacji).
LOKALIZACJE = {
    "Słupsk": (54.46, 17.03), "Szczecin": (53.43, 14.55), "Poznań": (52.41, 16.93),
    "Łódź": (51.75, 19.45), "Kielce": (50.87, 20.63), "Lublin": (51.25, 22.57),
}

# Kraje do porównania: nazwa -> (kod kraju Energy-Charts, strefa cenowa)
KRAJE = {"Niemcy": ("de", "DE-LU"), "Dania": ("dk", "DK1"), "Czechy": ("cz", "CZ")}

OZE_PREFIXES = ("solar", "wind", "hydro run", "hydro water", "biomass", "geothermal",
                "other renewable", "waste renewable")
NIE_PRODUKCJA = ("load", "share", "cross border", "consumption", "residual", "price")

# Orientacyjne współczynniki emisji (cykl życia, mediany IPCC AR5, g CO2-eq/kWh).
# To NIE są emisje bezpośrednie ani oficjalne dane pomiarowe.
EMISJE = {
    "Fossil hard coal": 820, "Fossil brown coal/lignite": 820, "Fossil gas": 490,
    "Biomass": 230, "Solar": 48, "Wind onshore": 11, "Wind offshore": 12,
    "Hydro Run-of-river and poundage": 24, "Hydro water reservoir": 24, "Nuclear": 12,
}

# Kolumny archiwum, które nie są seriami produkcji.
NIE_GENERACJA = {"Load", "price_eur_mwh", "wind_slupsk_kmh", "wind_mean_kmh", "solar_mean_wm2",
                 "temp_mean_c", "weather_source", "fetched_at_utc"}


def kategoria(nazwa: str):
    """Przypisuje serię produkcji z Energy-Charts do kategorii raportu (lub None, gdy to nie produkcja)."""
    l = nazwa.lower()
    if any(k in l for k in NIE_PRODUKCJA):
        return None
    if l.startswith("wind"):
        return "Wiatr"
    if l.startswith("solar"):
        return "Fotowoltaika"
    if l.startswith("biomass"):
        return "Biomasa"
    if l.startswith("hydro pumped"):
        return "Inne konwencjonalne"
    if l.startswith("hydro"):
        return "Woda"
    if l.startswith(("geothermal", "other renewable", "waste renewable")):
        return "Inne OZE"
    if "hard coal" in l or "brown coal" in l or "lignite" in l:
        return "Węgiel"
    if l == "fossil gas":
        return "Gaz"
    if l.startswith("nuclear"):
        return "Jądrowa"
    return "Inne konwencjonalne"


KATEGORIE_OZE = ["Wiatr", "Fotowoltaika", "Biomasa", "Woda", "Inne OZE"]
KATEGORIE_ALL = KATEGORIE_OZE + ["Węgiel", "Gaz", "Jądrowa", "Inne konwencjonalne"]

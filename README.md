# Monitor OZE i cen energii w Polsce

Automatycznie aktualizowany dashboard analityczny: jak produkcja z wiatru, słońca i innych źródeł odnawialnych oraz pogoda wiążą się z cenami energii na polskim Rynku Dnia Następnego (RDN).

**Dashboard:** [mateuszkurowski10.github.io/Poland-renewables-monitor](https://mateuszkurowski10.github.io/Poland-renewables-monitor/)
(adres rozróżnia wielkość liter) · [![Aktualizacja Raportu](https://github.com/mateuszkurowski10/Poland-renewables-monitor/actions/workflows/update-report.yml/badge.svg)](https://github.com/mateuszkurowski10/Poland-renewables-monitor/actions/workflows/update-report.yml)

## Najważniejsze funkcjonalności

- **Cztery okresy analizy** (7 dni, 30 dni, 90 dni, 12 miesięcy) z porównaniem do bezpośrednio poprzedzającego okresu; dla 12 miesięcy dodatkowo zmiany miesiąc do miesiąca i sezonowość.
- **Wskaźniki KPI i automatyczne wnioski** generowane z danych (udział OZE, cena RDN, zależność OZE–cena, zmiany w miksie).
- **Miks energetyczny i struktura OZE** w jednej palecie kolorów, wskaźnik wykorzystania mocy (*Capacity Factor*).
- **Ceny ujemne i niskie:** liczba godzin, najdłuższa seria, rozkład według godziny i dnia tygodnia, związek z fotowoltaiką i zapotrzebowaniem.
- **Statystyka:** korelacje Pearsona i Spearmana, trzy modele regresji OLS z błędami HAC (R², skorygowane R², współczynniki, przedziały ufności), diagnostyka (VIF, Breusch-Godfrey, Ljung-Box, Breusch-Pagan, reszty) i stabilność współczynników w podokresach.
- **Pogoda:** wiatr, promieniowanie i temperatura vs produkcja i zapotrzebowanie, prognoza na kolejne dni.
- **Emisje CO₂** (szacunek orientacyjny) i wypieranie węgla i gazu przez wiatr i słońce.
- **Porównanie z Niemcami, Danią i Czechami** (udział OZE, cena, różnica cen, struktura miksu).
- **Jakość danych:** status każdego źródła, aktualność, kompletność archiwum i historia uruchomień.
- **Eksport:** CSV z danymi godzinowymi wybranego okresu, PNG każdego wykresu (przycisk aparatu), PDF przez druk strony (z rozwiniętymi wszystkimi zakładkami).

## Technologie

Python 3.11 · pandas · NumPy · SciPy · statsmodels (OLS, testy diagnostyczne) · Plotly · Quarto · HTML/CSS/JavaScript (układ strony, zakładki, druk) · GitHub Actions · GitHub Pages · pytest. Wykresy tworzy Plotly (Matplotlib nie jest używany).

## Źródła danych i API

| Źródło | Dane | Uwagi |
|---|---|---|
| [Energy-Charts](https://api.energy-charts.info/) (Fraunhofer ISE) | produkcja według źródeł, zapotrzebowanie, ceny RDN, moc zainstalowana | limit: 2 zapytania/min (price: burst 2), obsługiwany przez token bucket i `Retry-After`; moc zainstalowana tylko rocznie (miesięczna wyłącznie dla Niemiec) |
| [Open-Meteo](https://open-meteo.com/) | wiatr 100 m, promieniowanie, temperatura (6 lokalizacji) | archiwum reanalizy dla danych starszych niż ok. 10 dni, prognoza dla nowszych |

Licencja: dane Energy-Charts są na CC BY 4.0 z atrybucją do energy-charts.info, jednak **ceny z większości stref są udostępniane wyłącznie do użytku prywatnego i wewnętrznego**. Raport zapisuje pole `license` z API; dopóki nie potwierdzi ono otwartej licencji, ceny nie trafiają do eksportów CSV. Przed publiczną prezentacją cen sprawdź warunki licencji źródła.

## Przykładowe analizy

- Zależność między udziałem OZE a ceną: korelacje, regresja i test, czy związek jest stabilny w czasie.
- Wpływ zapotrzebowania na ceny RDN: porównanie modeli z samym OZE, samym popytem i obydwoma czynnikami.
- Sezonowość produkcji z wiatru i fotowoltaiki oraz udziału węgla (strona 12 miesięcy).
- Analiza cen ujemnych: kiedy występują i jak wiążą się z produkcją z fotowoltaiki.
- Zależność produkcji OZE od pogody (z uwzględnieniem ograniczeń średniej z 6 miast).
- Porównanie struktury miksu i cen w Polsce, Niemczech, Danii i Czechach.

Konkretne wyniki zmieniają się z każdą aktualizacją, dlatego pokazuje je dashboard, a nie to README.

## Metodologia

Szczegóły (definicje, wzory, testy) opisuje strona [Metodologia](https://mateuszkurowski10.github.io/Poland-renewables-monitor/metodologia.html). W skrócie:

- dane godzinowe w UTC (jednoznaczne przy zmianie czasu), czas lokalny Europe/Warsaw liczony w analizie; brakujące godziny nie są uzupełniane,
- udział OZE ważony energią, liczony względem sumy serii produkcji (bez zapotrzebowania, salda wymiany i udziałów procentowych z API),
- *Capacity Factor* = produkcja / (moc zainstalowana × czas), bez założeń, gdy brak danych o mocy,
- błędy standardowe regresji HAC (Newey-West, do 24 opóźnień).

## Ograniczenia projektu

- **Korelacja, nie przyczynowość.** Modele pomijają ceny paliw i uprawnień do emisji, import, remonty i ograniczenia sieciowe.
- **Zależności czasowe** w danych godzinowych: bez korekty HAC testy byłyby zbyt optymistyczne; modele nie służą do prognoz.
- **Krótkie szeregi:** archiwum zaczyna się od zera i rośnie z każdym uruchomieniem (do ok. 400 dni wstecz uzupełniane etapami z powodu limitu API). Wnioski sezonowe wymagają kilku pełnych miesięcy, porównania rok do roku co najmniej dwóch lat.
- **Pogoda:** niewarzona średnia z 6 miast słabo odzwierciedla warunki przy farmach wiatrowych i fotowoltaicznych; brak wiarygodnych wag, więc ich nie zgadujemy.
- **Moc zainstalowana** jest roczna, więc *Capacity Factor* jest oszacowaniem górnym.
- **Emisje** to szacunek z współczynników cyklu życia (IPCC AR5), a nie emisje bezpośrednie ani oficjalne pomiary.
- **Dostępność API:** gdy źródło jest niedostępne (np. brak danych dla Danii), raport pokazuje komunikat i korzysta z archiwum; stare dane nie są prezentowane jako aktualne.

## Automatyzacja i GitHub Actions

Workflow `.github/workflows/update-report.yml` uruchamia się codziennie o 06:00 UTC, przy każdym pushu na `main` oraz ręcznie:

1. instalacja zależności i **testy automatyczne** (`pytest`),
2. **aktualizacja archiwum** (`scripts/update_data.py`): okno przyrostowe z ostatnich 14 dni (korekty danych) oraz uzupełnianie luk historycznych w ramach budżetu zapytań. Błąd jednego API nie zatrzymuje kolejnych kroków (`continue-on-error`),
3. renderowanie raportu (`quarto render`),
4. zapis zaktualizowanego archiwum (`data/`) w repozytorium,
5. publikacja w gałęzi `gh-pages`, z której działa GitHub Pages (**Settings → Pages → Deploy from a branch → gh-pages / root**).

Przy pierwszym uruchomieniu uruchom workflow ręcznie z większym budżetem zapytań (np. 120), a historia (do ok. 400 dni) będzie uzupełniana przez kolejne dni.

## Struktura repozytorium

```text
├── .github/workflows/update-report.yml  # testy, aktualizacja archiwum, render, publikacja
├── scripts/update_data.py               # pobieranie, scalanie bez duplikatów, statusy źródeł
├── src/oze/
│   ├── config.py                        # okresy, paleta kolorów, lokalizacje, współczynniki emisji
│   ├── fetch.py                         # klient API: limit zapytań, ponawianie, walidacja
│   ├── archive.py                       # archiwum godzinowe, luki, kompletność, statusy
│   ├── analysis.py                      # KPI, korelacje, OLS, diagnostyka, CF, sezonowość
│   └── report.py                        # sekcje raportu (wykresy, tabele, komunikaty)
├── data/                                # archiwum: hourly_pl.csv, hourly_neighbors.csv, meta.json, runs.csv, installed_power_pl.csv
├── tests/                               # testy jednostkowe i przepływu na danych syntetycznych
├── index.qmd, 30-dni.qmd, 90-dni.qmd, 12-miesiecy.qmd   # strony okresów (wspólna treść: _body.qmd)
├── jakosc-danych.qmd, metodologia.qmd
├── _quarto.yml, styles.css
└── requirements.txt, requirements-dev.txt
```

## Uruchomienie lokalne

```bash
pip install -r requirements-dev.txt
python -m pytest                                  # testy (dane syntetyczne, bez internetu)
python scripts/update_data.py --max-requests 120  # buduje archiwum w data/ (limit API: 2 zapytania/min)
quarto render                                     # wymaga Quarto >= 1.4; wynik w _site/
quarto preview                                    # podgląd lokalny
```

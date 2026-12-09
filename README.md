# Monitor OZE i cen energii w Polsce

[![Aktualizacja Raportu](https://github.com/mateuszkurowski10/Poland-renewables-monitor/actions/workflows/update-report.yml/badge.svg)](https://github.com/mateuszkurowski10/Poland-renewables-monitor/actions/workflows/update-report.yml)

Raport: [mateuszkurowski10.github.io/Poland-renewables-monitor](https://mateuszkurowski10.github.io/Poland-renewables-monitor/)

Projekt powstał, żeby na bieżąco śledzić, jak pogoda i generacja z wiatru oraz słońca wpływają na ceny energii na polskiej giełdzie. Zamiast ręcznie pobierać dane co tydzień, spiąłem cały proces w prosty skrypt, który sam odświeża raport w każdy poniedziałek rano.

## Co sprawdza raport

Kiedy w Polsce mocno wieje albo świeci słońce, tania energia z OZE wypiera z systemu drogie elektrownie węglowe i gazowe (tzw. efekt *merit order*), co zbija ceny na Rynku Dnia Następnego. Raport zbiera dane z ostatnich 7 dni (oraz z 7 dni wcześniej, do porównania). U góry są kluczowe wskaźniki i porównanie z poprzednim tygodniem, a szczegóły są podzielone na zakładki: *Miks i OZE*, *Ceny*, *Pogoda*, *Wypieranie i emisje* oraz *Kontekst*. W całym raporcie ten sam kolor zawsze oznacza to samo źródło lub wielkość. Raport pokazuje:
- kluczowe wskaźniki tygodnia (udział OZE, ceny RDN) ze zmianą względem poprzedniego tygodnia,
- produkcję z poszczególnych źródeł na tle cen giełdowych oraz średnią dobową moc z każdego źródła OZE,
- współczynnik wykorzystania mocy (*capacity factor*) wiatru i fotowoltaiki oraz rekordy tygodnia,
- średni profil dobowy udziału OZE i ceny,
- godziny z ceną ujemną lub bliską zera,
- zależność ceny od udziału OZE, od wiatru i od obciążenia rezydualnego (zapotrzebowanie minus wiatr i słońce), wraz z porównaniem prostych modeli regresji,
- szacunek, o ile każde dodatkowe 1000 MW z wiatru i słońca zmniejsza produkcję z węgla i gazu,
- zależność produkcji OZE od pogody (średnia z 6 lokalizacji) oraz prognozę wiatru i nasłonecznienia na kolejne 7 dni,
- orientacyjną intensywność emisyjną miksu (g CO₂/kWh),
- porównanie udziału OZE i cen z Niemcami, Danią i Czechami,
- trendy z archiwum, które rośnie z każdym uruchomieniem raportu.

Korelacja nie dowodzi przyczynowości: na cenę wpływają też popyt, import i dostępność elektrowni, więc sam udział OZE nie tłumaczy wszystkiego. Przy oknie 7 dni wyniki statystyczne są orientacyjne. Emisje liczone są ze współczynników cyklu życia (IPCC AR5), więc to szacunek, a nie oficjalny wskaźnik.

## Jak to działa

Całość opiera się na darmowych narzędziach i nie wymaga żadnych kluczy API:

1. **Pobieranie danych (Python + `requests`)** – skrypt pobiera z ostatnich 14 dni strukturę produkcji, ceny i moc zainstalowaną dla Polski (oraz miks i ceny sąsiadów) z otwartego API [Energy-Charts](https://api.energy-charts.info/), a dane pogodowe i prognozę z [Open-Meteo](https://open-meteo.com/) dla 6 lokalizacji (Słupsk, Szczecin, Poznań, Łódź, Kielce, Lublin; średnia ze wszystkich punktów, bez ważenia mocą instalacji). Zapytania są ponawiane (do 3 prób), a struktura odpowiedzi jest sprawdzana. Jeśli kluczowe źródło nie odpowie poprawnie, build przerywa się z komunikatem, więc na GitHub Pages zostaje ostatni poprawny raport. Sekcje dodatkowe (sąsiedzi, moc zainstalowana, prognoza) w razie błędu są pomijane, a reszta raportu się buduje.
2. **Czyszczenie i łączenie (`pandas`)** – źródła mają różne interwały, więc skrypt sprowadza je do pełnych godzin, zmienia strefę czasową na polską, liczy udział OZE (względem sumy źródeł produkcji, bez zapotrzebowania i salda wymiany) i dzieli dane na bieżący oraz poprzedni tydzień.
3. **Analiza (`statsmodels`)** – regresje OLS z odpornymi na autokorelację błędami standardowymi (HAC).
4. **Archiwum** – każde uruchomienie dopisuje jedno podsumowanie do `data/archiwum.csv` (maksymalnie jeden wiersz na dzień), które workflow zapisuje w repozytorium.
5. **Generowanie strony (Quarto + GitHub Actions)** – w każdy poniedziałek o 07:00 UTC GitHub renderuje `index.qmd` do strony HTML z wykresami `Plotly` i publikuje ją w gałęzi `gh-pages`, z której działa GitHub Pages.

## Publikacja (GitHub Pages)

Workflow zapisuje gotową stronę w gałęzi `gh-pages`, z której działa GitHub Pages (**Settings → Pages → Deploy from a branch → gh-pages / (root)**). Repozytorium musi być publiczne. Uwaga: adres strony rozróżnia wielkość liter, więc link musi wyglądać dokładnie tak jak nazwa repozytorium (`Poland-renewables-monitor`).

## Pliki w repozytorium

```text
├── .github/workflows/
│   └── update-report.yml   # Harmonogram, renderowanie, zapis archiwum i publikacja
├── data/
│   └── archiwum.csv        # Tygodniowe podsumowania (tworzone automatycznie)
├── _quarto.yml             # Ustawienia strony w Quarto (motyw, język, układ)
├── styles.css              # Dodatkowe style: karty wskaźników, zakładki, tabele, typografia
├── index.qmd               # Główny skrypt: pobranie danych, obliczenia i wykresy
└── requirements.txt        # Potrzebne biblioteki Pythona
```

## Uruchomienie lokalnie

```bash
pip install -r requirements.txt
quarto render index.qmd
```

Wymagany jest [Quarto](https://quarto.org/) w wersji co najmniej 1.4 (raport używa wyrażeń `{python}` w tekście). Gotowa strona pojawi się w folderze `_site`.

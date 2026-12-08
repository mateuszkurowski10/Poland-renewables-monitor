# Monitor OZE i cen energii w Polsce

[![Aktualizacja Raportu](https://github.com/mateuszkurowski10/poland-renewables-monitor/actions/workflows/update-report.yml/badge.svg)](https://github.com/mateuszkurowski10/poland-renewables-monitor/actions/workflows/update-report.yml)

Raport: [mateuszkurowski10.github.io/poland-renewables-monitor](https://mateuszkurowski10.github.io/poland-renewables-monitor/)

Projekt powstał, żeby na bieżąco śledzić, jak pogoda i generacja z wiatru oraz słońca wpływają na ceny energii na polskiej giełdzie. Zamiast ręcznie pobierać dane co tydzień, spiąłem cały proces w prosty skrypt, który sam odświeża raport w każdy poniedziałek rano.

## Co sprawdza raport

Kiedy w Polsce mocno wieje albo świeci słońce, tania energia z OZE wypiera z systemu drogie elektrownie węglowe i gazowe (tzw. efekt *merit order*), co zbija ceny na Rynku Dnia Następnego. Raport zbiera dane z ostatnich 7 dni (oraz z 7 dni wcześniej, do porównania) i pokazuje:
- kluczowe wskaźniki tygodnia: średni i maksymalny udział OZE oraz średnią i minimalną cenę RDN, wraz ze zmianą względem poprzedniego tygodnia,
- ile prądu wyprodukowały poszczególne źródła (węgiel kamienny i brunatny, gaz, wiatr, fotowoltaika, biomasa) na tle cen giełdowych,
- średni profil dobowy: jak w ciągu doby zmieniają się udział OZE i cena,
- jak mocno udział OZE i wiatr na Pomorzu wiążą się ze spadkami cen za MWh. Raport podaje korelację zwykłą oraz po odjęciu profilu dobowego (żeby wpływ pory dnia nie mieszał się z wpływem OZE), a na wykresie rozrzutu jest linia regresji OLS.

Korelacja nie dowodzi przyczynowości: na cenę wpływają też popyt, import i dostępność elektrowni, więc sam udział OZE nie tłumaczy wszystkiego.

## Jak to działa

Całość opiera się na darmowych narzędziach i nie wymaga żadnych kluczy API:

1. **Pobieranie danych (Python + `requests`)** – skrypt pobiera z ostatnich 14 dni strukturę produkcji i ceny dla polskiej strefy (`PL`) z otwartego API [Energy-Charts](https://api.energy-charts.info/), a dane pogodowe (wiatr na 100 m n.p.t. i nasłonecznienie) z [Open-Meteo](https://open-meteo.com/). Zapytania są ponawiane (do 3 prób), a struktura odpowiedzi jest sprawdzana. Jeśli źródło nie odpowie poprawnie, build przerywa się z komunikatem, więc na GitHub Pages zostaje ostatni poprawny raport zamiast niekompletnego.
2. **Czyszczenie i łączenie (`pandas`)** – źródła mają różne interwały (15-minutowe i godzinowe), więc skrypt sprowadza je do pełnych godzin, zmienia strefę czasową na polską, liczy udział OZE i dzieli dane na bieżący oraz poprzedni tydzień.
3. **Analiza (`statsmodels`)** – linia regresji na wykresie rozrzutu liczona jest metodą najmniejszych kwadratów (OLS).
4. **Generowanie strony (Quarto + GitHub Actions)** – w każdy poniedziałek o 07:00 UTC GitHub odpala skrypt u siebie, składa z pliku `index.qmd` gotową stronę HTML z wykresami `Plotly` i wystawia ją na GitHub Pages.

## Pliki w repozytorium

```text
├── .github/workflows/
│   └── update-report.yml   # Harmonogram i automatyczna publikacja na GitHub Pages
├── _quarto.yml             # Ustawienia strony w Quarto (motyw, język, układ)
├── styles.css              # Dodatkowe style: karty wskaźników, tabele, typografia
├── index.qmd               # Główny skrypt: pobranie danych, obliczenia i wykresy
└── requirements.txt        # Potrzebne biblioteki Pythona
```

## Uruchomienie lokalnie

```bash
pip install -r requirements.txt
quarto render index.qmd
```

Wymagany jest [Quarto](https://quarto.org/) w wersji co najmniej 1.4 (raport używa wyrażeń `{python}` w tekście). Gotowa strona pojawi się w folderze `_site`.

# Monitor OZE i cen energii w Polsce

[![Aktualizacja Raportu](https://github.com/mateuszkurowski10/poland-renewables-monitor/actions/workflows/update-report.yml/badge.svg)](https://github.com/mateuszkurowski10/poland-renewables-monitor/actions/workflows/update-report.yml)

Raport: [mateuszkurowski10.github.io/poland-renewables-monitor](https://mateuszkurowski10.github.io/poland-renewables-monitor/)

Projekt powstał, żeby na bieżąco śledzić, jak pogoda i generacja z wiatru oraz słońca wpływają na ceny energii na polskiej giełdzie. Zamiast ręcznie pobierać dane co tydzień, spiąłem cały proces w prosty skrypt, który sam odświeża raport w każdy poniedziałek rano.

## Co sprawdza raport

Kiedy w Polsce mocno wieje albo świeci słońce, tania energia z OZE wypiera z systemu drogie elektrownie węglowe i gazowe (tzw. efekt *merit order*), co zbija ceny na Rynku Dnia Następnego. Raport zbiera dane z ostatnich 7 dni i pokazuje:
- ile prądu wyprodukowały poszczególne źródła (węgiel kamienny i brunatny, gaz, wiatr, fotowoltaika, biomasa),
- jaki był procentowy udział OZE w całym miksie godzina po godzinie,
- jak mocno wiatr na Pomorzu i nasłonecznienie w centrum kraju korelują ze spadkami cen za MWh.

## Jak to działa

Całość opiera się na darmowych narzędziach i nie wymaga żadnych kluczy API:

1. **Pobieranie danych (Python + `requests`)** – skrypt pobiera strukturę produkcji i ceny dla polskiej strefy (`PL`) z otwartego API [Energy-Charts](https://api.energy-charts.info/), a dane pogodowe (wiatr na 100 m n.p.t. i nasłonecznienie) z [Open-Meteo](https://open-meteo.com/).
2. **Czyszczenie i łączenie (`pandas`)** – źródła mają różne interwały (15-minutowe i godzinowe), więc skrypt sprowadza je do pełnych godzin, zmienia strefę czasową na polską i liczy udział OZE.
3. **Generowanie strony (Quarto + GitHub Actions)** – w każdy poniedziałek o 07:00 UTC GitHub odpala skrypt u siebie, składa z pliku `index.qmd` gotową stronę HTML z wykresami `Plotly` i wystawia ją na GitHub Pages.

## Pliki w repozytorium

```text
├── .github/workflows/
│   └── update-report.yml   # Harmonogram i automatyczna publikacja na GitHub Pages
├── _quarto.yml             # Ustawienia wyglądu strony w Quarto
├── index.qmd               # Główny skrypt: pobranie danych, obliczenia i wykresy
└── requirements.txt        # Potrzebne biblioteki Pythona

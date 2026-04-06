# Lagerplatsoversikt

Flet-app for att lasa in `location-*.csv`, klassificera plockplatser och visa en sammanstallning over lagerplatser per agare, zon (`A`, `SK`, `Brand`, `Grav`, `KAM`, `UTE`, `EH`) och lagringsform.
Appen laser ocksa senaste `v_ask_item_summary_stock_automation-*.csv` for att visa plocktabellerna som `ledig / ledig+0 / total`.
Den laser dessutom senaste `v_ask_article_buffertpallet-*.csv` for att visa en separat kortsektion for buffertplatser.
Den laser aven senaste `v_ask_pick_log_full-*.csv` och `v_ask_order_log-*.csv` for en separat anvandningsflik med plockdag, orderdag och sortimentsbyte.

## Funktioner

- läser senaste `location-*.csv` i projektets `data`-mapp som standard
- laser senaste `v_ask_item_summary_stock_automation-*.csv` automatiskt for belaggning
- laser senaste `v_ask_article_buffertpallet-*.csv` automatiskt for buffertkort
- kan ladda annan CSV manuellt
- sammanstaller platser per agare, zon och lagringsform
- visar plocktabeller som `ledig / ledig+0 plocksaldo / total`
- visar plockkort dar `Plockplatser` betyder inkluderade plockplatser och `Lediga` betyder helt lediga plockplatser
- visar en separat buffertsektion dar `Buffertplatser` betyder inkluderade buffertplatser och `Lediga` betyder helt lediga buffertplatser
- har en egen flik `Anvandning` som bygger pa picklogg + orderlogg
- separerar `Plockdag` och `Orderdag` i anvandningsfliken
- visar sortimentsbyte dag for dag med unika artiklar och sekundart artikel+plockplats
- visar artiklar pa flera plockplatser och mest anvanda plockplatser
- har drilldown-flikar for tabellceller med sok/filter och export av aktuellt urval
- exporterar sammanfattning och klassade rader till projektets `exports`-mapp
- dokumenterar reglerna i `lagerplatsregler.md`

## Installera

```bash
python -m pip install -r requirements.txt
```

## Kora lokalt

```bash
python app.py
```

## Kora med Flet CLI

```bash
flet run app.py
```

## Web senare

Arkitekturen ar delad i:

- `platsanalys.analysis` for filinlasning och summeringar
- `platsanalys.rules` for agar- och zonregler
- `platsanalys.exports` for export
- `app.py` for Flet-granssnittet

Det gor att samma analysmotor kan ateranvandas om appen senare publiceras som webbapp.

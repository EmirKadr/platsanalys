# Lagerplatsregler

## Syfte

Detta dokument beskriver hur `location-*.csv` i projektets `data`-mapp ska tolkas för att avgöra:

- vilken agare en plockplats tillhor
- vilken zon platsen ska raknas som
- om platsen ska raknas som hyllplats, vanlig plats eller ej tillamplig

Appen anvander endast rader dar `Typ = P`.

## Datakalla

- Primär fil: senaste `location-*.csv` i projektets `data`-mapp
- Filformat: tabbseparerad CSV
- Nyckelfalt: `Lagerplats`, `Typ`, `Detalj`

## Regelmatris

| Regelordning | Monster | Agare | Zon | Lagringsform | Kommentar |
| --- | --- | --- | --- | --- | --- |
| 1 | `BA*` | Exkluderad | Ej klassad | Ej tillampligt | BA ska inte raknas in |
| 2 | `AA03A-AA14C` | Granngarden | A | Krattplats | Vanlig zon med egen lagringsform |
| 3 | `AA23-AA69` | Granngarden | Grav | Ej tillampligt | Automatisk pafyllning |
| 4 | `AA15-AA22`, `AA70-AA75` | Granngarden | A | Ej tillampligt | Ovriga AA-platser i v1 |
| 5 | `ZBRAND*`, `EXPLO*` | Granngarden | Brand | Ej tillampligt | Brandplatser |
| 6 | `BN*` | Granngarden | EH | Bokstav sist = Hyllplats, annars Vanlig | Ehandelsgang |
| 7 | `BO*`, `BP*`, `BQ*` | Granngarden | SK | Bokstav sist = Hyllplats, annars Vanlig | Skrymmande B-zoner |
| 8 | `SK*` | Granngarden | SK | Ej tillampligt | Skrymmande specialplatser |
| 9 | `KAM*` | Granngarden | KAM | Ej tillampligt | Kampanjplatser |
| 10 | `UTE*` | Granngarden | UTE | Ej tillampligt | Palltak |
| 11 | ovriga `B*` | Granngarden | A | Bokstav sist = Hyllplats, annars Vanlig | B-prefix som inte matchat tidigare regel |
| 12 | `M1BR*`, `M2BR*`, `MBR*` | Mestergruppen | Brand | Bokstav sist = Hyllplats, annars Vanlig | Brandplockplatser |
| 13 | `MGOLV*`, `MLIST*` | Mestergruppen | SK | Bokstav sist = Hyllplats, annars Vanlig | Skrymmande plockplatser |
| 14 | `L*` | Mestergruppen | A | Bokstav sist = Hyllplats, annars Vanlig | Ordinarie plockplatser |
| 15 | allt ovrigt | Exkluderad | Ej klassad | Ej tillampligt | Saknar regel i v1 |

## Exempel per regel

- Granngarden A + krattplats: `AA03A`, `AA14C`
- Granngarden Grav: `AA23`, `AA69`
- Granngarden A: `AA15`, `AA75`
- Granngarden Brand: `ZBRAND01011`, `EXPLO01`
- Granngarden EH: `BN01012A`, `BN01013`
- Granngarden SK: `BO01012A`, `BP11021`, `BQ02011`, `SK10`
- Granngarden KAM: `KAM01`
- Granngarden UTE: `UTE11`
- Mestergruppen Brand: `M1BR01011`, `M2BR07012A`, `MBR07011`
- Mestergruppen SK: `MGOLV10`, `MLIST002`
- Mestergruppen A: `LA03011`, `LA03012A`
- Exkluderad: `BA01011`, `SPECIAL 1`, `24PORT`

## Specialzoner och exkluderingar

- `BA*` exkluderas helt.
- Koder som inte matchar nagon regel hamnar som `Exkluderad` med orsak `Ingen matchande regel`.
- Exkluderade rader visas i GUI och export men raknas inte in under Granngarden eller Mestergruppen.
- `Krattplats` raknas som lagringsform, inte som zon.

## Hur GUI:t raknar

- Oversiktskorten for plock visar inkluderade plockplatser under `Plockplatser`, helt lediga plockplatser under `Lediga`, samt Granngarden, Mestergruppen och exkluderade.
- Oversiktskorten for buffert visar inkluderade buffertplatser under `Buffertplatser`, helt lediga buffertplatser under `Lediga`, samt Granngarden, Mestergruppen och exkluderade.
- Matrisen `zon x agare` summerar `zone`.
- Matrisen `lagringsform x agare` summerar `storage_form`.
- Bada matriserna visar `ledig / ledig+0 plocksaldo / total`.
- Fliken `Anvandning` bygger pa `picklogg + orderlogg` och ar separat fran lagerplatsklassificeringen i `location`.
- Export av sammanfattning skriver aggregerade counts.
- Export av klassade rader skriver en rad per lagerplats med bade klassificering och originalkolumner.

# Problem Space – Platsanalys

## Vad vi bygger och varför
En Flet-app (Python) som ger lagerpersonal och planerare ett verktyg för att aktivt styra vilket artikelsortiment som ska ha fast plockplats. Appen läser in lagerdata, pickloggar och orderloggar och presenterar en helhetsbild av kapacitetsläge, tvångsbytesfrekvens och artikelklassificering.

Syftet är att gå från reaktiv brandkårsutryckning till aktiv sortimentsstyrning.

## Problemet vi löser

**Rotproblemet:** Fel artiklar upptar plockplatserna. Ingen aktiv beslutsprocess finns för vilka artiklar som ska ha fast plockplats — det styrs av tröghet och slump.

**Konsekvenserna:**
- 82% av alla artikelbyten i GG A-zon är kapacitetstvångsbyte (ny artikel tvingade ut den förra)
- 28% av utbytta artiklar behövs tillbaka på plockplats inom 3 dagar
- ~54 platsrörelser per dag, varav en stor del är onödiga
- Lågfrekvensartiklar blockerar platser som högfrekvensartiklar behöver

Det är **inte** ett kapacitetsproblem i sig — det är ett sortimentsstyrningsproblem.

## Fasta begränsningar (kan ej påverkas)

- **Två separata bolag:** GG (Granngården) och MG (Mestergruppen) delar lager men ska alltid analyseras helt separat
- **Pallplatser är kritisk resurs:** Nya artiklar på pall kan inte placeras på hyllplatser — de är inte utbytbara
- **30/70-regeln:** ~30% av ordrar plockas dagen FÖRE avgång (förtidsplock), ~70% plockas samma dag. Kapacitetsbehovet måste alltid räknas som tvådagars-perspektiv
- **Datafiler namnges med timestamp** och måste hämtas löpande — det finns ingen live-databaskoppling
- **Orderdag finns inte direkt i pickloggen** — måste beräknas genom att koppla picklogg mot orderlogg via `Ordernr`

## Påverkbara faktorer

- Vilka artiklar som klassas som "Stanna alltid / Mellanzon / Kan lämna / Kritisk"
- Tröskelvärdena för klassificeringen (default: ≥60% tvådagarsfrekvens = stanna alltid)
- Hur kampanjartiklar identifieras och nedviktas (hög toppighet, kort aktiv period, bred synkad distribution)
- Dagliga rekommendationer om vad som ska flyttas ut/in
- Export av arbetslister till lagerpersonal

## Regler och insikter

**Bolagsidentifiering:**
Använd alltid kolumnen `Bolag` för att separera GG och MG — inte platsnamnkonventioner (de överlappar ibland).

**Hyllplats vs pallplats:**
- Hyllplats: platsnamnet slutar på bokstav (ex. `BK09012A`)
- Pallplats: platsnamnet slutar på siffra (ex. `BK09012`)

**Picklogg vs pick location-logg — får INTE blandas ihop:**
- `v_ask_pick_log_full` = plockaktivitet (vad som plockades, när)
- `v_ask_pick_location_log` = plockplatstilldelning (vilka artiklar är satta på vilka platser)

**Tvångsbyte-definition:**
- Kapacitetstvång = ny artikel kom in på samma plats inom 24h efter att förra åkte ut
- Aktivt val = platsen stod tom >24h innan ny artikel placerades

**Kampanjartiklar:**
Känns igen på hög toppighet, kort aktiv period (2–10 dagar), bred synkad distribution till många butiker samtidigt. Ska nedviktas i "stanna alltid" trots tillfälligt hög volym.

**Artikelklassificering (GG A-zon):**

| Kategori | Kriterium | Ca antal |
|----------|-----------|----------|
| Stanna alltid | ≥60% tvådagarsfrekvens | ~377 |
| Mellanzon | 30–60% | ~466 |
| Kan lämna | <30% OCH har buffert | ~297 |
| Kritisk | <30% OCH saknar buffert | ~217 |
| Aldrig plockad | 0 plockningar på 29 dagar | ~52 |

**Kritisk-kategorin** får inte lämna plockplats utan att buffert ordnas först.

## Öppna frågor

- Hur valideras 60%/30%-trösklarna mot verksamhetens erfarenhet? (de är förslag, inte definitiva)
- Vad är rätt hantering av "Övrigt"-kategorin (~6 000 artiklar från platser utan matchande namnregel)?
- Säsongsartiklar: hur skiljer vi "aldrig plockad pga fel säsong" från "aldrig plockad pga utgånget sortiment"?
- Ska appen publiceras som webbapp längre fram? (arkitekturen stödjer det redan)
- Push till GitHub misslyckades vid setup — behöver undersökas

## Lärdomar längs vägen

- **MG A-zon är inte ett problem** (2 185 lediga platser, 71% tvångsbyte vs 82% för GG). MG:s kritiska zon är Brand (98,3% tvångsbyte)
- **Butiksordrar är behovsstyrda, inte standardiserade** — samma butik får sällan samma mix vid nästa leverans (Jaccard ~0.038), men kedjan totalt är stabil (91.5% återkomst månad till månad)
- En bättre framtida plockplatsmodell bör väga fyra dimensioner: närvarofrekvens, butiksbredd, stabilitet över tid, och kampanjprofil — inte bara ren plockfrekvens

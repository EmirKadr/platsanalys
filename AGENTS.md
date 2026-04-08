# Platsanalys – Wiki Schema

## Syfte
Analysverktyg för optimering av plockplatser i lagerverksamhet. Täcker två bolag: **GG (Granngården)** och **MG (Mestergruppen)**. GG och MG ska alltid hållas separerade i all analys.

## Struktur
- `raw/` – Källmaterial (artiklar, dokument, anteckningar). Läses men ändras aldrig.
- `data/` – CSV-datafiler från lagersystemet. Läses men ändras aldrig.
- `wiki/` – LLM-genererade wikisidor. Claude/Codex äger detta lager helt.
- `wiki/index.md` – Innehållskatalog. Uppdateras vid varje ingest.
- `wiki/log.md` – Append-only logg. Format: `## [ÅÅÅÅ-MM-DD] operation | Titel`
- `exports/` – Genererade CSV-exporter från analysen.

## Sidkategorier i wikin
- **Problem & domän** – Rotkänsla, tvångsbyte, 30/70-regeln, kapacitetsläge
- **Sortiment** – Kategorier, tröskelv­är­den, tvåfrekvens, kampanjartiklar
- **Platser & klassificering** – Lagerplatskoder, zoner, förvaringsformer
- **Datakällor** – CSV-filer, tolkningsram, logistikflöde
- **Analysmoduler** – Kodgenomgångar och affärslogik i platsanalys/
- **Insikter & beslut** – Löpande lärdomar och beslut som fattas under projektet

## Namngivningskonventioner
- Problem/domän: `wiki/problem-*.md`
- Sortiment: `wiki/sortiment-*.md`
- Platser: `wiki/platser-*.md` eller `wiki/location-*.md`
- Datakällor: `wiki/data-*.md`
- Analysmoduler: `wiki/modul-*.md`
- Insikter: `wiki/insikt-*.md`

## Ingest-workflow
1. Lägg källmaterial i `raw/`
2. Säg "ingest [filnamn]"
3. Agent läser källan, diskuterar nyckelinsikter, skriver wikisida, uppdaterar relevanta sidor, `wiki/index.md` och `wiki/log.md`

## Kritiska domänregler
- **Separera alltid GG och MG** – använd `Bolag`-kolumnen, inte platsnamnsmönster
- **pick_log ≠ pick_location_log** – pick_log är aktivitet (vad som plockades), pick_location_log är placeringar (vad som finns var) – källan för tvångsbyte-analys
- **Hyllplats vs vanlig/pallplats** – platskod slutar på bokstav = hyllplats, siffra = vanlig. Ny pall kan INTE placeras på hyllplats.
- **Tvångsbyte** = ny artikel på samma plats inom 24h efter att förra lämnade = kapacitetstvång, inte aktivt val

# Platsanalys – Projektbeskrivning och Kunskapsunderlag

> Det här dokumentet beskriver helheten av projektet: vad vi analyserar, varför, vad vi har hittat, hur vi tänker och hur appen ska fungera. Syftet är att en agent eller person snabbt ska kunna sätta sig in i sammanhanget utan att behöva läsa om hela analysen från grunden.

---

## 1. Bakgrund och syfte

Vi driver ett lager med plockplatser för två bolag som arbetar helt separat:

- **GG – Granngården**
- **MG – Mestergruppen**

Varje bolag har sina egna zoner, artiklar och arbetsflöden. De ska **alltid analyseras separat** – deras problem ser olika ut och deras lösningar är olika.

### Varför finns det ett problem?

Plockplatser är en begränsad resurs. När en ny artikel behöver in på plockplats och det inte finns ledig plats måste en annan artikel tvångsflyttes ut. Det vi har upptäckt är att **82% av alla byten i GG A-zon är kapacitetstvångsbyte** – det vill säga att en ny artikel kom in på platsen inom 24 timmar efter att den förra åkte ut. Det är inte ett planerat beslut, det är brandkårsutryckning.

Konsekvensen: **28% av artiklarna som byts ut behövs tillbaka på plockplats inom 3 dagar.** Det skapar onödigt arbete, längre plocktider och sämre effektivitet.

Grundproblemet är **inte** att det finns för lite plats totalt – det är att fel artiklar upptar platserna. Det är ett **sortimentsstyrningsproblem**, inte ett kapacitetsproblem i sig.

---

## 2. Viktiga insikter från analysen

### 2.1 Orderdatum vs avgångsdatum – "30/70-regeln"

Detta är en av de viktigaste insikterna för att förstå kapacitetsbehovet:

- Fältet `Order` i pickloggen visar **avgångsdatumet** – den dag ordern ska lämna lagret.
- Fältet `Datum` visar **plockdatumet** – den dag artikeln faktiskt plockades.
- **~30% av ordrarna plockas dagen INNAN avgång** (förtidsplock).
- **~70% plockas SAMMA dag** som avgång.

**Konsekvensen:** Under eftermiddagen varje dag finns det ett överlappsfönster då plockplatserna måste täcka **två dagars sortiment samtidigt** – dagens avgång (70%) och morgondagens avgång (30% förtidsplock).

På en typisk dag behövs **~656 unika artiklar** i GG A-zon under detta peak-fönster. På toppdagar upp till **~838 artiklar**.

Det betyder att kapacitetsbehovet inte kan beräknas utifrån en enskild dags ordervolym – det måste alltid räknas som tvådag-perspektiv.

### 2.2 Kapacitetsläge GG A-zon (dagsläget)

| Mått | Värde |
|------|-------|
| Totalt antal plockplatser A-zon | 1 364 |
| Belagda platser | 1 323 |
| Lediga platser | 41 |
| Beläggningsgrad | 96% |
| Varav vanliga (pallplatser) belagda | 602 |
| Varav hyllplatser belagda | 799 |
| Lediga pallplatser | 23 |
| Lediga hyllplatser | 23 |

Kapaciteten är alltså i praktiken full – det är **pallplatserna** som är den kritiska resursen eftersom nya artiklar som tas in på pall inte kan placeras på en hyllplats.

### 2.3 Hur många byten är tvångsbyte vs aktivt val?

Analysen baseras på `v_ask_pick_location_log` som loggar **fysiska rörelser** av artiklar på plockplatser (inte bara plockaktivitet).

**Definition:**
- **Kapacitetstvång**: ny artikel kom in på samma plats inom 24 timmar efter att en artikel åkte ut.
- **Aktivt val**: platsen stod tom mer än 24 timmar innan ny artikel placerades.

| Bolag | Zon | Tvångsbyte % | Aktiva val % | Tvång→tillbaka 3d |
|-------|-----|-------------|-------------|-------------------|
| GG | A | 82,5% | 17,5% | 26% |
| GG | SK | 89,6% | 10,4% | 30% |
| GG | KAM | 92,9% | 7,1% | 10% |
| GG | EH | 80,3% | 19,7% | 15% |
| GG | Grav | 74,4% | 25,6% | 22% |
| MG | A | 71,0% | 29,0% | 8% |
| MG | Brand | 98,3% | 1,7% | 5% |

**Notering om MG:** Mestergruppen har generellt bättre läge i A-zonen (71% tvång vs 82% för GG) och en lägre återkomstfrekvens (8% vs 26%). MG Brand är extremt hårt tryckt med 98,3% tvångsbyte.

### 2.4 Artiklar som byts ut men kommer tillbaka

Av alla artiklar som **fysiskt lämnat** GG A-zon plockplats de senaste 30 dagarna:
- **28,3%** kom tillbaka till en plockplats inom 3 dagar
- **47,6%** kom tillbaka inom 7 dagar
- **52,4%** kom inte tillbaka inom 7 dagar (dessa byten var troligen korrekta)

Snitt: **54 platsrörelser per dag** i GG A-zon.

### 2.5 Väntetid innan ny artikel – mönster

| Tid | Antal byten |
|-----|-------------|
| 0–1 timme | 1 012 (46%) |
| 1–4 timmar | 325 (15%) |
| 4–24 timmar | 475 (21%) |
| 1–3 dagar | 274 (12%) |
| 3–7 dagar | 120 (5%) |
| 7+ dagar | 6 (<1%) |

Nästan hälften av alla byten sker inom en timme – det är tydliga reaktiva beslut utan utrymme för planering.

### 2.6 Hyllplats vs vanlig plats (pallplats)

**Avgörande skillnad för beslutsfattande:**

- **Vanlig plats (pallplats):** Kan ta emot en hel inkommande pall. Dessa är den kritiska resursen när nya artiklar ska in i sortimentet.
- **Hyllplats:** Identifieras av att platsnamnet slutar på en bokstav (ex. `BK09012A`, `BN01013A`). Kan inte ta en hel pall – passar bara för komplettering av befintliga artiklar.

Av de 191 "kan frigöras"-platser vi identifierade:
- **36 är vanliga (pallplatser)** – verkligt användbara för nya artiklar
- **136 är hyllplatser** – frigörs men löser inte pallplatsbristen

Om de 36 frigörs: totalt **59 lediga pallplatser** (mot dagens 23).

### 2.7 Orderrytm mellan butiker och tecken på kampanjvaror

Följande analys bygger på **GG**, med **alla ordernummer som börjar på `PR` exkluderade**, och med butik tolkad som `Kundnr.` i orderloggen. Syftet var att förstå om butikerna får samma sortiment samtidigt, om samma butik får samma artiklar igen nästa gång, och hur kampanjvaror kan kännas igen i detaljkundorder.

#### Kedjan är stabil – butiksorderna är inte det

- Underlaget innehåller **104 butiker**, **2 499 orderhuvuden** och **30 orderdagar** (`2026-02-12` till `2026-03-25`).
- På **kedjenivå** är sortimentet relativt stabilt:
  - vecka till vecka återkommer ungefär **71–84%** av artiklarna i nästa vecka
  - **1 817 artiklar** finns med i alla fem hela veckor som kunde jämföras
  - mellan februari och mars återkommer **91,5%** av februaris artiklar i mars
  - mars adderar **931** artiklar och tappar **383**, vilket tyder på **breddning**, inte total sortimentsreset
- På **butiksnivå** är orderinnehållet däremot mycket rörligt:
  - två butiker samma orderdag har i snitt bara cirka **0,117** i Jaccard-likhet
  - samma butik mot sin **nästa** leverans har i snitt bara cirka **0,038**
  - samma butik **7 dagar senare** ligger fortfarande lågt, cirka **0,041**

**Slutsats:** kedjan verkar ha ett stabilt totalutbud, men varje butik får ett behovsstyrt utsnitt av det utbudet. Det ser **inte** ut som att "alla butiker får samma artiklar" och det ser inte heller ut som att "samma butik får nästan samma mix igen nästa gång".

#### Leveransrytmen är fastare än innehållet

- Det går ut order till ungefär **41,5 butiker per dag** i snitt.
- Tydlig veckorytm:
  - **Fredag:** tyngst, cirka **47,5** butiker per dag
  - **Tisdag:** cirka **44**
  - **Måndag:** cirka **42**
  - **Onsdag/Torsdag:** något lägre
- Vanligaste mellanrum mellan en butiks leveranser är **4**, **2**, **3** och **5** dagar. Det finns också en del rena **7-dagarsmönster**.

**Tolkning:** leveransfönstren verkar följa fasta rutter eller veckodagar, men artikelmixen i varje leverans är flexibel och styrd av behov, säsong eller kampanjtryck.

#### Hur kampanjvaror känns igen i orderlinjerna

Kampanjvaror beter sig annorlunda än basvaror. De känns igen på att de:

- går till **många butiker samtidigt** eller inom några få dagar
- har **kort aktiv period**, ofta **2–10 dagar**
- når en tydlig **peak** på en specifik dag
- ofta kommer i **familjer av SKU:er**: flera storlekar, färger eller närliggande artiklar samtidigt
- är **breda i distribution men koncentrerade i tid**

Exempel på tydliga synkroniserade vågor:

- **2026-03-10:** flera `PLASTKRUKA STRIPES`-varianter gick till i princip alla aktiva butiker den dagen
- **2026-03-11:** flera `MONSTER DOG BONE BROTH`-varianter gick brett samtidigt
- **2026-03-17:** flera storlekar av `BLUNDSTONE 400` gick ut parallellt
- **2026-03-24:** `MINILÖVKORG`, `KOLLEKTION HANDSKAR FAVORITER` och `GRÄSKLIPPARE 48V COMBI 340e KIT` stack ut som tydliga pushar

Detta är viktiga signaler för plockplatsbeslut: en artikel kan se "viktig" ut i en kort period utan att vara en långsiktig kandidat för fast plockplats.

#### Hur basvaror ser ut i samma data

Basvaror eller mer evergreen-liknande artiklar har oftare följande mönster:

- många butiker totalt
- **lång tidsutsträckning**, ofta **20–40+ dagar**
- lägre koncentration till en enskild toppdag
- återkommer i flera mindre vågor istället för i en enda push

Exempel på mer stabila breda artiklar i underlaget:

- `HÄSTFODER GG ORIGINAL PELLETS 20KG`
- `TORK TOALETTPAPPER 42X45M`
- `TALGBOLLAR INSEKTSFETT 8-PACK`
- `FODERSKOPA GRANNGÅRDEN`

**Praktisk konsekvens:** kampanjvaror bör i framtida modell ges lägre vikt för "stanna alltid", medan långsträckta återkommande artiklar bör få högre vikt.

---

## 3. Sortimentsstyrning – kärnkonceptet

### Vad är problemet?

Idag styrs vilka artiklar som sitter på plockplats av **tröghet och slump**. En artikel hamnar där för att någon lade den där, och den stannar kvar tills kapacitetstvånget tvingar ut den. Ingen har aktivt beslutat "den här artikeln ska ha fast plockplats."

Resultatet: platser blockeras av lågfrekvensartiklar, medan högfrekvensartiklar tvingas rotera in och ut.

### Vad är lösningen?

Definiera en **godkänd lista** – artiklar som alltid ska ha plockplats oavsett tillfällig aktivitet. Allt utanför listan lever i buffert och hämtas till plockplats enbart när ordertryck uppstår.

### Beslutsmatris för plockplats

En artikel bör tilldelas kategori baserat på **tvådagarsfrekvens** (hur ofta den ingick i tvådagarssortimentet – alltså antingen plockad för dagens avgång eller som förtidsplock) och **buffertillgång**:

| Kategori | Kriterium | Antal GG A-zon |
|----------|-----------|----------------|
| **Stanna alltid** | Ingår i tvådagarssortimentet ≥60% av dagarna | ~377 artiklar |
| **Mellanzon** | Ingår 30–60% av dagarna | ~466 artiklar |
| **Kan lämna** | Ingår <30% av dagarna OCH har buffert | ~297 artiklar |
| **Kritisk** | Ingår <30% av dagarna OCH saknar buffert | ~217 artiklar |
| **Aldrig plockad** | 0 plockningar på 29 dagar | ~52 artiklar |
| **Totalt** | | ~1 409 artiklar |

**Notering om "Kritisk":** Dessa artiklar ska inte lämna plockplats utan aktiv hantering av buffert först – om de åker ut finns ingenting att falla tillbaka på.

**Notering om "Aldrig plockad":** Dessa bör granskas manuellt – troliga orsaker är utgånget sortiment, felinlagda artiklar eller säsongsartiklar utanför säsong.

### Om vi styr sortimentet aktivt

Om de ~349 artiklarna i "kan lämna" + "aldrig plockad" aktivt flyttas till buffert:
- Frigjorda pallplatser: upp till 59 totalt
- Tvångsbytena minskar inte direkt till noll, men det skapas ett **planeringsfönster** – ni kan välja vilka artiklar som roterar istället för att låta stunden avgöra
- Artiklar i "stanna alltid" behöver aldrig bytas ut = de 26% onödiga tvångsbytena (som kom tillbaka inom 3 dagar) försvinner i stor utsträckning

### 3.1 Vad orderrytm-analysen betyder för framtida plockplatsmodell

Den nya insikten från detaljkundorder är att en artikel inte bara ska bedömas på **hur ofta den plockas**, utan också på **vilken typ av efterfrågemönster den har**.

En bättre framtida modell för "stanna kvar / byt ut" bör därför väga in minst fyra separata dimensioner:

1. **Närvarofrekvens i orderdagar**
   Hur stor andel av dagar eller veckor artikeln faktiskt förekommer i det verkliga kundorderflödet.

2. **Bredd i butiksnätet**
   Hur många olika butiker artikeln går till. En artikel som går till många butiker under lång tid är starkare kandidat för fast plockplats än en artikel som bara går tungt till få butiker.

3. **Stabilitet över tid**
   Om artikeln återkommer vecka efter vecka eller om den kommer i en kort synkad våg. Kampanjartiklar kan få höga volymer kortsiktigt men bör inte automatiskt klassas som "stanna alltid".

4. **Toppighet / kampanjprofil**
   Hur koncentrerad artikeln är till få dagar. Hög toppighet och kort livslängd är tecken på kampanj eller push, inte på permanent plockplatsbehov.

Detta betyder att en framtida score för plockplats inte bör vara en enda frekvenströskel. Den bör vara en kombination, till exempel:

- hög **veckonärvaro**
- hög **butiksbredd**
- låg **kampanjkoncentration**
- rimlig **buffertillgång**
- gärna stöd av faktisk **retur-risk**: om artikeln tas bort, hur ofta måste den tillbaka snabbt?

Med andra ord: en artikel ska stanna kvar på plockplats för att den är **stabilt viktig**, inte bara för att den hade en stark toppvecka.

---

## 4. Viktiga begrepp – Plockdag vs Orderdag

Det här är en av de vanligaste källorna till förvirring i analysen och måste hållas isär konsekvent.

### Orderdag
Dagen då ordern är **planerad att avgå** – det vill säga leveransdatumet ur kundens perspektiv. Används för att förstå **hur stort ett dags sortiment egentligen är**: vilka artiklar behöver vara tillgängliga på plockplats för att klara alla ordrar som ska avgå den dagen?

Orderdag är rätt dimension att använda när man planerar sortimentsstyrning, beräknar kapacitetsbehov och svarar på frågan *"vilka artiklar behöver vi ha framme?"*

### Plockdag
Dagen då en artikel **faktiskt plockades fysiskt**. Visar vad som verkligen hände i lagret – inte vad som var tänkt. På grund av 30/70-regeln stämmer plockdag och orderdag ofta inte överens.

Plockdag är rätt dimension när man analyserar arbetsbelastning, personalplanering och faktisk aktivitet per dag.

### Hur de hänger ihop – 30/70-regeln
En order med orderdag tisdag kan ha plockdag måndag (förtidsplock, ~30%) eller tisdag (expressplock samma dag, ~70%). Det betyder att om du analyserar måndag med plockdag-perspektiv ser du **både** måndagens ordrar **och** en del av tisdagens ordrar. Om du använder orderdag ser du exakt vilka ordrar som tillhör en specifik avgångsdag.

**Praktisk konsekvens:** Analysera alltid sortimentsbehov per orderdag. Analysera arbetsbelastning och faktisk plockaktivitet per plockdag.

### Hur orderdag beräknas tekniskt

Orderdag finns **inte** direkt i pickloggen. Den beräknas genom att **koppla ihop orderloggen och pickloggen**:

- `v_ask_pick_log_full` innehåller `Ordernr` och `Datum` (plockdag)
- `v_ask_order_log` innehåller `Ordernr` och `Order datum` (orderdag/avgångsdag)
- Kopplingen sker på `Ordernr` → då kan varje plockrad få sin orderdag

Utan den här kopplingen kan man inte skilja förtidsplock från expressplock, och man kan inte beräkna tvådagarssortimentet korrekt.

---

## 5. Datafiler och innehåll

### Primära filer (hämtas löpande, namnges med timestamp)

| Fil | Innehåll | Nyckelkolumner |
|-----|----------|----------------|
| `location-*.csv` | Alla lagerplatser, klassificering, typ | `Lagerplats`, `Typ` (P=plock), `Detalj` |
| `v_ask_item_summary_stock_automation-*.csv` | Artiklar med plockplats, saldo, buffert | `Artikel`, `Plockplats`, `Plocksaldo`, `Buffertsaldo`, `Klassificering` |
| `v_ask_pick_log_full-*.csv` | **Plockaktivitet** – vad som faktiskt plockades | `Datum` (plockdag), `Lokation`, `Artikelnr`, `Ordernr` |
| `v_ask_order_log-*.csv` | Orderhuvuden med avgångsdatum | `Ordernr`, `Order datum` (orderdag/avgångsdag), `Lev. datum` |
| `v_ask_article_buffertpallet-*.csv` | Buffertpalldata per artikel och plats | `Lagerplats`, `Artikel`, `Antal`, `Status` |
| `v_ask_pick_location_log-*.csv` | **Plockplatstilldelning** – vilka artiklar är satta på vilka platser | `Artikel`, `Tidigare plats`, `Ny plats`, `Bolag`, `Timestamp` |

### Kritisk distinktion: picklogg vs pick location-logg

Dessa två filer mäter helt olika saker och får **inte** blandas ihop:

**`v_ask_pick_log_full`** – Plockaktivitet
Visar att en artikel *plockades* från en plats ett visst datum. Används för att förstå efterfrågefrekvens, arbetsbelastning och faktisk plockvolym. Säger ingenting om vad som är *satt* på en plats – en artikel kan sitta på en plockplats utan att synas här om ingen order krävde den den dagen.

**`v_ask_pick_location_log`** – Plockplatstilldelning
Visar när en artikel *tilldelades* eller *avlägsnades* från en plockplats. Det är den faktiska sortimentsstyrningen – varje rad är ett aktivt beslut om vad som ska sitta var. Används för att förstå kapacitetstvång vs aktivt val, hur länge artiklar sitter på platser, och omsättningstakt i sortimentet.

- `Ny plats` tom = artikel tas bort från plockplatsen
- `Tidigare plats` tom = artikel tilldelas en plockplats
- Båda ifyllda = artikel flyttas mellan två platser

**Orderdag beräknas alltid** genom att koppla pickloggen (`Ordernr`) mot orderloggen (`Order datum`) – den finns inte direkt i pickloggen.

### Bolagsidentifiering

Använd **alltid** kolumnen `Bolag` för att separera GG och MG – använd **inte** platsnamnkonventioner som proxy eftersom dessa ibland överlappar.

---

## 5. Zonklassificering

Reglerna är dokumenterade i detalj i `lagerplatsregler.md`. Kortversion:

### Granngården (GG)
| Zon | Mönster | Kommentar |
|-----|---------|-----------|
| A | `AA03A–AA14C`, `AA15–AA22`, `AA70–AA75`, övriga `B*` | Huvudzon |
| Grav | `AA23–AA69` | Automatisk påfyllning |
| Brand | `ZBRAND*`, `EXPLO*` | Brandplatser |
| EH | `BN*` | E-handelsgång |
| SK | `BO*`, `BP*`, `BQ*`, `SK*` | Skrymmande |
| KAM | `KAM*` | Kampanjplatser |
| UTE | `UTE*` | Palltak |

### Mestergruppen (MG)
| Zon | Mönster |
|-----|---------|
| A | `L*` |
| Brand | `M1BR*`, `M2BR*`, `MBR*` |
| SK | `MGOLV*`, `MLIST*` |

### Lagringsform
- **Hyllplats**: platsnamnet slutar på en bokstav (ex. `BK09012A`)
- **Vanlig (pallplats)**: platsnamnet slutar på en siffra (ex. `BK09012`)

---

## 6. Planerad appstruktur

Appen byggs i **Flet** (Python). Bolag (GG/MG) väljs **globalt** – en växlare som sitter synlig överallt och påverkar all data på alla flikar.

### Flik 1 – Översikt *(befintlig, behålls)*
Nulägesbild av plockplatser per ägare, zon och lagringsform. Visar ledig/belagd/total.

### Flik 2 – Problemläge *(ny)*
Svarar på: **hur illa är det just nu?**

- Tvångsbyte % vs aktivt val per zon (stapeldiagram)
- Andel utbytta artiklar som kom tillbaka inom 3 och 7 dagar
- Kapacitetsutnyttjande pallplatser vs hyllplatser per zon
- Väntetidsfördelning (hur snabbt kom ny artikel efter byte)
- Trend över tid – blir vi bättre eller sämre?
- Drilldown per zon och per artikel

### Flik 3 – Sortimentstyrning *(ny)*
Svarar på: **vilka artiklar ska ha fast plockplats?**

- Inställningspanel: justera tröskelvärden (ex. "stanna alltid = ≥X% tvådagarsfrekvens")
- Tre listor baserade på kriterierna: Stanna alltid / Mellanzon / Kan lämna
- Separat sektion för "Aldrig plockad" – dessa behöver manuell granskning
- Visar konsekvens av vald tröskel: hur många platser frigörs? Hur många pallplatser?
- Filtrerbart och exporterbart

### Flik 4 – Daglig styrning *(ny)*
Svarar på: **vad gör vi idag?**

- Rekommendationslista: "dessa artiklar bör flyttas ut idag" (baserat på sortimentsstyrningen)
- Varningslista: "dessa artiklar har högt plocktryck men saknar plockplats just nu"
- Flaggar om "stanna alltid"-artiklar saknar plockplats
- Enkelt att exportera som arbetslista för lagerpersonal

### Flik 5 – Användning *(uppdateras)*
Befintlig flik med plockdag, orderdag och sortimentsbyte. Uppdateras så att graferna visas i **relation till sortimentsstyrningens tröskelvärden** – är en artikel på rätt sida av gränsen för sin kategori?

---

## 7. Nyckeltal att följa löpande

| KPI | Beskrivning | Mål |
|-----|-------------|-----|
| Tvångsbyte % | Andel byten där ny artikel kom in inom 24h | Minska från 82% |
| Återkomst 3d % | Andel utbytta artiklar som kom tillbaka inom 3 dagar | Minska från 28% |
| Pallplatsbeläggning | Andel belagda pallplatser i A-zon | Under 90% |
| Sortimentsstabilitet | Andel "stanna alltid"-artiklar som faktiskt var på plats | Öka mot 100% |
| Onödiga rörelser/dag | Antal platsrörelser som i efterhand visade sig onödiga | Minska från 54/dag |

---

## 8. Vad vi inte vet / förbehåll

- **Pickloggen visar aktivitet, inte tilldelning.** En artikel kan sitta på en plats utan att plockas. `v_ask_pick_location_log` är den korrekta källan för faktiska platsrörelser.
- **Säsongsvariationer:** Analysperioden (feb–mars 2026) täcker säsongsstart för trädgård/utemiljö. Vissa "aldrig plockade" artiklar kan vara korrekt placerade men utanför sin säsong.
- **Frekvenströsklar är förslag**, inte definitiva. 60%/30% som gräns för "stanna alltid" vs "kan lämna" bör valideras mot verksamhetens erfarenhet.
- **MG A-zon har 2 185 lediga platser** – det är inte ett problem där. Fokus för MG bör ligga på Brand-zonen (98,3% tvångsbyte).
- **"Övrigt"-kategorin** i pickloggen innehåller ~6 000 artiklar från platser utan matchande namnregel – dessa behöver undersökas separat.

### 8.1 Nästa analyser som skulle förbättra plockplatsuträkningen

För att gå från enkel frekvensmodell till verklig beslutsmodell bör följande analyser prioriteras:

1. **Artikelns butiksbredd per vecka**
   Mät hur många olika butiker artikeln når per vecka, inte bara totalt. Det fångar om en artikel är brett relevant just nu.

2. **Stabilitet vecka-för-vecka per artikel**
   Beräkna i hur många veckor artikeln förekommer och hur jämnt den fördelar sig. Detta skiljer basvaror från korta kampanjvågor.

3. **Kampanjdetektor på artikelnivå**
   Märk artiklar som "kampanjlika" om de har hög toppighet, kort livslängd och bred synkad distribution. Dessa ska nedviktas i "stanna alltid".

4. **Ledtid till nästa efterfråga efter uttag**
   För artiklar som lämnar plockplats: hur många dagar går det tills nästa verkliga kundorder kräver dem igen? Detta är ett av de starkaste beslutsmåtten för om uttaget var rätt eller fel.

5. **Täckningsgrad från buffert**
   Om en artikel saknar plockplats men har buffert, hur snabbt och hur ofta måste den hämtas? En artikel med hög efterfråga men långsam/ dyr påfyllnad bör ofta få fast plockplats trots att den inte har hög daglig frekvens.

6. **Plockkostnad / hanteringskostnad per artikel**
   Små, ofta plockade eller ergonomiskt dyra artiklar kan förtjäna plockplats även om frekvensen inte är extrem. Modellen blir bättre om rörelsekostnad vägs in.

7. **Veckodagsprofil**
   Vissa artiklar kan vara mycket stabila på specifika veckodagar eller rutter. Då kan de behöva plockplats trots lägre totalfrekvens.

8. **Säsongsindex**
   Jämför samma artikel över flera månader eller år om data finns. Då kan man skilja verklig evergreen från återkommande säsongsvaror.

9. **Butikskluster**
   Om butiker faller i tydliga kluster med liknande ordermönster kan detta användas för att förutse vilka artikelvågor som kommer härnäst.

10. **Riskscore för felaktigt uttag**
    Kombinera: låg buffert, hög veckonärvaro, hög butiksbredd och kort tid till nästa order. Det blir en praktisk score för artiklar som absolut inte bör bytas ut.

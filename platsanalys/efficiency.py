"""
Effektivitetsanalys för plockplatser.

Analyserar pick_location_log (faktiska tilldelningar) och pick_log (plockaktivitet)
för att beräkna tvångsbyte, sortimentskategorier och dagliga rekommendationer.
"""
from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from .rules import OWNER_GRANNGARDEN, OWNER_MESTERGRUPPEN, classify_location
from .models import LocationRecord

EXCLUDED_PICK_LOG_ZONES = {"R", "H"}

# ── Sortimentskategorier ──────────────────────────────────────────────────────
CATEGORY_STANNA  = "Stanna alltid"
CATEGORY_MELLAN  = "Mellanzon"
CATEGORY_LAMNA   = "Kan lämna"
CATEGORY_KRITISK = "Kritisk"
CATEGORY_ALDRIG  = "Aldrig plockad"

CATEGORY_ORDER = [
    CATEGORY_STANNA,
    CATEGORY_MELLAN,
    CATEGORY_LAMNA,
    CATEGORY_KRITISK,
    CATEGORY_ALDRIG,
]

CATEGORY_COLORS = {
    CATEGORY_STANNA:  "#2e7d32",
    CATEGORY_MELLAN:  "#f57c00",
    CATEGORY_LAMNA:   "#1565c0",
    CATEGORY_KRITISK: "#c62828",
    CATEGORY_ALDRIG:  "#616161",
}

# Trösklar för kategorisering (tvådagsfrekvens)
THRESHOLD_STANNA = 60.0   # >= 60% av dagar → stanna alltid
THRESHOLD_LAMNA  = 30.0   # < 30% av dagar  → kan lämna / kritisk


# ── Dataklasser ───────────────────────────────────────────────────────────────

@dataclass
class ZoneSwapStats:
    """Bytesstatistik per zon och bolag."""
    owner: str
    zone: str
    total_out: int = 0
    forced_count: int = 0      # ny artikel inom 24h
    active_count: int = 0      # plats stod tom >24h
    forced_return_3d: int = 0  # tvångsbyte där utbytt art kom tillbaka ≤3 dagar
    active_return_7d: int = 0  # aktivt val där utbytt art kom tillbaka ≤7 dagar
    evicted_picked_next_day: int = 0  # utbytt artikel plockades någonstans inom 2 dagar

    @property
    def forced_pct(self) -> float:
        total = self.forced_count + self.active_count
        return 100 * self.forced_count / total if total else 0.0

    @property
    def forced_return_pct(self) -> float:
        return 100 * self.forced_return_3d / self.forced_count if self.forced_count else 0.0


@dataclass
class WaitTimeDistribution:
    """Fördelning av väntetid (h) innan ny artikel efter ett byte."""
    owner: str
    zone: str
    bins: dict[str, int] = field(default_factory=dict)   # label → count


@dataclass
class ArticleCategory:
    """Kategorisering av en artikel på plockplats."""
    article_nr: str
    description: str
    pick_location: str
    owner: str
    zone: str
    storage_form: str
    category: str
    two_day_pct: float        # % av dagar ingick i tvådagarssortiment
    pick_days: int
    total_days: int
    buffer_qty: int
    pick_saldo: int


@dataclass
class CapacityStats:
    """Kapacitetsstatistik per zon och bolag."""
    owner: str
    zone: str
    total: int = 0
    vanlig_total: int = 0
    hyll_total: int = 0
    vanlig_lediga: int = 0
    hyll_lediga: int = 0

    @property
    def vanlig_belagda(self) -> int:
        return self.vanlig_total - self.vanlig_lediga

    @property
    def hyll_belagda(self) -> int:
        return self.hyll_total - self.hyll_lediga

    @property
    def belaggning_pct(self) -> float:
        return 100 * (self.total - self.vanlig_lediga - self.hyll_lediga) / self.total if self.total else 0.0


@dataclass
class EfficiencySummary:
    """Samlat resultat från effektivitetsanalysen."""
    source_file: Path
    generated_at: datetime

    # Bytesstatistik
    swap_stats: list[ZoneSwapStats] = field(default_factory=list)
    wait_distributions: list[WaitTimeDistribution] = field(default_factory=list)
    moves_per_day: dict[str, int] = field(default_factory=dict)  # datum → antal ut-rörelser

    # Sortimentskategorier
    article_categories: list[ArticleCategory] = field(default_factory=list)
    total_days_in_log: int = 0

    # Kapacitet
    capacity_stats: list[CapacityStats] = field(default_factory=list)

    # Daglig styrning
    recommendations_move_out: list[ArticleCategory] = field(default_factory=list)
    recommendations_missing: list[dict] = field(default_factory=list)

    error: str = ""


# ── Inläsning ─────────────────────────────────────────────────────────────────

_PICK_LOCATION_LOG_REQUIRED = {"Bolag", "Artikel", "Tidigare plats", "Ny plats", "Timestamp"}

def load_pick_location_log(path: Path) -> list[dict]:
    """Läser pick_location_log och returnerar alla rader som dict."""
    rows = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        missing = _PICK_LOCATION_LOG_REQUIRED - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"pick_location_log saknar kolumner: {', '.join(sorted(missing))}")
        for raw in reader:
            rows.append({k: (v or "").strip() for k, v in raw.items()})
    return rows


def load_item_summary(path: Path) -> dict[tuple[str, str], dict]:
    """Läser item summary och returnerar dict keyed på (bolag, artikel)."""
    items = {}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for raw in reader:
            art = (raw.get("Artikel") or "").strip()
            bolag = (raw.get("Bolag") or "").strip()
            if art:
                items[(bolag, art)] = {k: (v or "").strip() for k, v in raw.items()}
    return items


def load_pick_log_rows(path: Path) -> list[dict]:
    """Läser pickloggen och returnerar relevanta kolumner. Filtrerar bort zon R och H."""
    rows = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for raw in reader:
            row = {k: (v or "").strip() for k, v in raw.items()}
            if row.get("Zon", "") in EXCLUDED_PICK_LOG_ZONES:
                continue
            rows.append(row)
    return rows


def load_order_dates_map(path: Path) -> dict[str, str]:
    """Ordernr → orderdag (YYYY-MM-DD)."""
    dates = {}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for raw in reader:
            nr = (raw.get("Ordernr") or "").strip()
            d = (raw.get("Order datum") or "").strip()[:10]
            if nr and d:
                dates[nr] = d
    return dates


# ── Klassificering ────────────────────────────────────────────────────────────

def _classify_owner_zone_storage(plats: str, bolag: str) -> tuple[str, str, str]:
    """Returnerar (owner, zone, storage_form) för en plockplats med bolagsvalidering."""
    rec = LocationRecord(lagerplats=plats, typ="P", detalj="", raw={})
    cl = classify_location(rec)

    # Validera att klassad ägare stämmer med bolagskolumnen i loggen
    if bolag == "GG" and cl.owner_group != OWNER_GRANNGARDEN:
        return ("", "", "")
    if bolag == "MG" and cl.owner_group != OWNER_MESTERGRUPPEN:
        return ("", "", "")

    return (cl.owner_group, cl.zone, cl.storage_form)


def _is_real_pick_location(plats: str) -> bool:
    """Filtrerar bort specialplatser utan namnkonvention."""
    if not plats:
        return False
    skip = {"EP", "AutoS", "AUTOSTORE", "BUFFERTUPP", "BuffertUpp",
            "DANSALDA", "ELSALDA", "1234567891234", "1"}
    if plats in skip:
        return False
    if plats.startswith(("EP", "Auto", "Buffert", "BA")):
        return False
    return True


# ── Tvångsbyten ───────────────────────────────────────────────────────────────

def analyze_forced_swaps(
    loc_log_rows: list[dict],
    pick_log_rows: list[dict],
    order_dates: dict[str, str],
) -> tuple[list[ZoneSwapStats], list[WaitTimeDistribution], dict[str, int]]:
    """
    Analyserar forced swaps vs aktiva val per zon/bolag.
    Returnerar (swap_stats, wait_distributions, moves_per_day).

    Logik:
    - Kapacitetstvång: ny artikel på samma plats inom 24h efter att föregående åkte ut
    - Aktivt val: platsen stod tom >24h

    Återkomst mäts mot: utbytt artikel tilldelades en plockplats igen inom 3/7 dagar.
    """
    # Bygg pick-datum per artikel: (bolag, artikel) → set av plockdatum
    art_pick_dates_pl: dict[tuple[str, str], set] = defaultdict(set)
    for r in pick_log_rows:
        bolag_r = r.get("Bolag", "")
        art_r = r.get("Artikelnr", "")
        datum_r = r.get("Datum", "")
        if not art_r or not datum_r:
            continue
        try:
            d = datetime.strptime(datum_r[:10], "%Y-%m-%d").date()
            art_pick_dates_pl[(bolag_r, art_r)].add(d)
        except ValueError:
            pass

    # Bygg plats-tidslinje: (bolag, plats) → sorted list av (ts, typ, artikel)
    plats_events: dict[tuple[str, str], list[tuple[datetime, str, str]]] = defaultdict(list)

    for r in loc_log_rows:
        bolag = r.get("Bolag", "")
        gamla = r.get("Tidigare plats", "")
        nya = r.get("Ny plats", "")
        art = r.get("Artikel", "")
        ts_str = r.get("Timestamp", "")
        if not ts_str:
            continue
        try:
            ts = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue

        if _is_real_pick_location(gamla):
            plats_events[(bolag, gamla)].append((ts, "UT", art))
        if _is_real_pick_location(nya):
            plats_events[(bolag, nya)].append((ts, "IN", art))

    # Bygg: (bolag, artikel) → lista av IN-datum
    art_in_dates: dict[tuple[str, str], list[datetime.date]] = defaultdict(list)
    for r in loc_log_rows:
        bolag = r.get("Bolag", "")
        nya = r.get("Ny plats", "")
        art = r.get("Artikel", "")
        ts_str = r.get("Timestamp", "")
        if not ts_str or not _is_real_pick_location(nya) or not art:
            continue
        try:
            ts = datetime.strptime(ts_str, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        art_in_dates[(bolag, art)].append(ts.date())

    # Aggregera per (owner, zone)
    stats: dict[tuple[str, str], ZoneSwapStats] = {}
    wait_data: dict[tuple[str, str], list[float]] = defaultdict(list)
    moves_per_day: dict[str, int] = defaultdict(int)

    for (bolag, plats), events in plats_events.items():
        owner, zone, _ = _classify_owner_zone_storage(plats, bolag)
        if not owner or not zone:
            continue

        key = (owner, zone)
        if key not in stats:
            stats[key] = ZoneSwapStats(owner=owner, zone=zone)

        events_sorted = sorted(events, key=lambda x: x[0])

        for i, ev in enumerate(events_sorted):
            if ev[1] != "UT":
                continue
            ts_ut, _, art_ut = ev
            stats[key].total_out += 1
            moves_per_day[ts_ut.strftime("%Y-%m-%d")] += 1

            # Nästa IN på samma plats
            next_in = next((e for e in events_sorted[i + 1:] if e[1] == "IN"), None)

            # Kom utbytt artikel tillbaka inom 3 dagar?
            kom_tillbaka_3d = any(
                ts_ut.date() < d <= ts_ut.date() + timedelta(days=3)
                for d in art_in_dates.get((bolag, art_ut), [])
            )
            kom_tillbaka_7d = any(
                ts_ut.date() < d <= ts_ut.date() + timedelta(days=7)
                for d in art_in_dates.get((bolag, art_ut), [])
            )

            # Plockades artikel inom 2 dagar (oavsett var)?
            picked_next_day = any(
                ts_ut.date() < d <= ts_ut.date() + timedelta(days=2)
                for d in art_pick_dates_pl.get((bolag, art_ut), set())
            )
            if picked_next_day:
                stats[key].evicted_picked_next_day += 1

            if next_in:
                vantetid_h = (next_in[0] - ts_ut).total_seconds() / 3600
                wait_data[key].append(vantetid_h)

                if vantetid_h <= 24:
                    stats[key].forced_count += 1
                    if kom_tillbaka_3d:
                        stats[key].forced_return_3d += 1
                else:
                    stats[key].active_count += 1
                    if kom_tillbaka_7d:
                        stats[key].active_return_7d += 1

    # Bygg väntetidsfördelning
    wait_bins = [
        (0, 1, "0–1h"),
        (1, 4, "1–4h"),
        (4, 24, "4–24h"),
        (24, 72, "1–3 dagar"),
        (72, 168, "3–7 dagar"),
        (168, float("inf"), "7+ dagar"),
    ]
    wait_distributions = []
    for key, hours_list in wait_data.items():
        owner, zone = key
        bins = {}
        for lo, hi, label in wait_bins:
            bins[label] = sum(1 for h in hours_list if lo <= h < hi)
        wait_distributions.append(WaitTimeDistribution(owner=owner, zone=zone, bins=bins))

    return (
        list(stats.values()),
        wait_distributions,
        dict(moves_per_day),
    )


# ── Sortimentskategorier ──────────────────────────────────────────────────────

def analyze_sortiment_categories(
    loc_log_rows: list[dict],
    pick_log_rows: list[dict],
    order_dates: dict[str, str],
    item_summary: dict[str, dict],
    threshold_stanna: float = THRESHOLD_STANNA,
    threshold_lamna: float = THRESHOLD_LAMNA,
) -> list[ArticleCategory]:
    """
    Kategoriserar artiklar som just nu sitter på plockplatser.

    Tvådagsfrekvens = hur stor andel av dagarna ingick artikeln i tvådagarssortimentet
    (plockades för samma dag ELLER förtidsplock för nästa dag).
    """
    # Bygg orderdag-lookup
    order_day_map: dict[str, str] = order_dates  # ordernr → YYYY-MM-DD

    # Bygg per artikel: dagar i tvådagarssortiment + plockdagar
    art_tvadagar: dict[str, set[str]] = defaultdict(set)
    art_plockdagar: dict[str, set[str]] = defaultdict(set)
    all_days: set[str] = set()

    for r in pick_log_rows:
        art = r.get("Artikelnr", "")
        lok = r.get("Lokation", "")
        plock_d_raw = r.get("Datum", "")
        ordernr = r.get("Ordernr", "")
        if not art or not plock_d_raw:
            continue

        # Normera plockdag
        try:
            if len(plock_d_raw) == 8:  # YYYYMMDD
                plock_d = datetime.strptime(plock_d_raw, "%Y%m%d").strftime("%Y-%m-%d")
            else:
                plock_d = plock_d_raw[:10]
        except ValueError:
            continue

        all_days.add(plock_d)
        art_plockdagar[art].add(plock_d)

        # Räkna som tvådagarssortiment om orderdag == plockdag ELLER orderdag == plock+1
        order_d = order_day_map.get(ordernr, "")
        if order_d:
            try:
                pd = datetime.strptime(plock_d, "%Y-%m-%d").date()
                od = datetime.strptime(order_d, "%Y-%m-%d").date()
                diff = (od - pd).days
                if diff in (0, 1):
                    art_tvadagar[art].add(plock_d)
            except ValueError:
                pass

    total_days = len(all_days)

    # Hitta artiklar som för tillfället har plockplats (från item_summary)
    # och klassificera dem
    result = []
    for (bolag, art_nr), item in item_summary.items():
        pp = item.get("Plockplats", "").strip()
        if not pp:
            continue

        owner, zone, storage = _classify_owner_zone_storage(pp, bolag)
        if not owner:
            continue

        pick_days_count = len(art_plockdagar.get(art_nr, set()))
        two_day_count = len(art_tvadagar.get(art_nr, set()))
        two_day_pct = 100 * two_day_count / total_days if total_days > 0 else 0.0

        try:
            buffert = int(item.get("Buffertsaldo", "0").replace(",", "").replace(" ", "") or 0)
        except (ValueError, AttributeError):
            buffert = 0
        try:
            plock_saldo = int(item.get("Plocksaldo", "0").replace(",", "").replace(" ", "") or 0)
        except (ValueError, AttributeError):
            plock_saldo = 0

        # Kategorisering
        if pick_days_count == 0:
            category = CATEGORY_ALDRIG
        elif two_day_pct >= threshold_stanna:
            category = CATEGORY_STANNA
        elif two_day_pct >= threshold_lamna:
            category = CATEGORY_MELLAN
        elif buffert > 0:
            category = CATEGORY_LAMNA
        else:
            category = CATEGORY_KRITISK

        result.append(ArticleCategory(
            article_nr=art_nr,
            description=item.get("Beskrivning", "").strip(),
            pick_location=pp,
            owner=owner,
            zone=zone,
            storage_form=storage,
            category=category,
            two_day_pct=round(two_day_pct, 1),
            pick_days=pick_days_count,
            total_days=total_days,
            buffer_qty=buffert,
            pick_saldo=plock_saldo,
        ))

    return result


# ── Kapacitetsstatistik ───────────────────────────────────────────────────────

def analyze_capacity(
    location_records,
    item_summary: dict[str, dict],
) -> list[CapacityStats]:
    """
    Beräknar kapacitetsstatistik (vanlig/hyll, ledig/belagd) per zon/bolag.
    Använder location-filen som källa för totalt antal platser
    och item_summary för att se vilka som är belagda.
    """
    from .rules import STORAGE_HYLL, STORAGE_KRATTA, STORAGE_VANLIG

    belagda: set[str] = set()
    for item in item_summary.values():
        pp = item.get("Plockplats", "").strip()
        if pp:
            belagda.add(pp.upper())

    stats: dict[tuple[str, str], CapacityStats] = {}

    for rec in location_records:
        if rec.typ != "P":
            continue
        from .rules import classify_location
        cl = classify_location(rec)
        if not cl.included:
            continue
        owner = cl.owner_group
        zone = cl.zone
        storage = cl.storage_form

        key = (owner, zone)
        if key not in stats:
            stats[key] = CapacityStats(owner=owner, zone=zone)

        s = stats[key]
        s.total += 1
        is_belagd = rec.lagerplats.upper() in belagda

        if storage == STORAGE_VANLIG or storage == STORAGE_KRATTA:
            s.vanlig_total += 1
            if not is_belagd:
                s.vanlig_lediga += 1
        else:
            s.hyll_total += 1
            if not is_belagd:
                s.hyll_lediga += 1

    return list(stats.values())


# ── Daglig styrning ───────────────────────────────────────────────────────────

def build_daily_recommendations(
    article_categories: list[ArticleCategory],
    item_summary: dict[str, dict],
) -> tuple[list[ArticleCategory], list[dict]]:
    """
    Returnerar:
    - move_out: artiklar som bör lämna plockplatsen (Kan lämna + Aldrig plockad, har buffert)
    - missing: artiklar med högt ordertryck men utan plockplats
    """
    # Flytta ut: Kan lämna eller Aldrig plockad, har buffert, vanlig plats (pallplats prioriteras)
    move_out = [
        a for a in article_categories
        if a.category in (CATEGORY_LAMNA, CATEGORY_ALDRIG) and a.buffer_qty > 0
    ]
    move_out.sort(key=lambda a: (a.two_day_pct, -a.buffer_qty))

    # Saknar plockplats men har ordertryck: artiklar med kundorder men ingen plockplats
    missing = []
    for (bolag, art_nr), item in item_summary.items():
        pp = item.get("Plockplats", "").strip()
        if pp:
            continue
        try:
            kundorder = int(item.get("Kundorder", "0").replace(",", "") or 0)
        except (ValueError, AttributeError):
            kundorder = 0
        if kundorder <= 0:
            continue
        missing.append({
            "article_nr": art_nr,
            "description": item.get("Beskrivning", "").strip(),
            "bolag": bolag,
            "kundorder": kundorder,
            "buffertsaldo": item.get("Buffertsaldo", "0"),
        })
    missing.sort(key=lambda x: -x["kundorder"])

    return move_out, missing[:100]


# ── Huvudfunktion ─────────────────────────────────────────────────────────────

def analyze_efficiency(
    pick_location_log_path: Path,
    pick_log_path: Path,
    order_log_path: Path,
    item_summary_path: Path,
    location_records,
) -> EfficiencySummary:
    """Kör hela effektivitetsanalysen och returnerar ett EfficiencySummary."""
    try:
        loc_log_rows = load_pick_location_log(pick_location_log_path)
        pick_log_rows = load_pick_log_rows(pick_log_path)
        order_dates = load_order_dates_map(order_log_path)
        item_summary = load_item_summary(item_summary_path)

        swap_stats, wait_distributions, moves_per_day = analyze_forced_swaps(
            loc_log_rows, pick_log_rows, order_dates
        )
        article_categories = analyze_sortiment_categories(
            loc_log_rows, pick_log_rows, order_dates, item_summary
        )
        capacity_stats = analyze_capacity(location_records, item_summary)
        move_out, missing = build_daily_recommendations(article_categories, item_summary)

        return EfficiencySummary(
            source_file=pick_location_log_path,
            generated_at=datetime.now(),
            swap_stats=swap_stats,
            wait_distributions=wait_distributions,
            moves_per_day=dict(moves_per_day),
            article_categories=article_categories,
            total_days_in_log=len(set(
                r.get("Datum", "") for r in pick_log_rows if r.get("Datum", "")
            )),
            capacity_stats=capacity_stats,
            recommendations_move_out=move_out,
            recommendations_missing=missing,
        )

    except Exception as exc:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception("analyze_efficiency misslyckades")
        return EfficiencySummary(
            source_file=pick_location_log_path,
            generated_at=datetime.now(),
            error=str(exc),
        )

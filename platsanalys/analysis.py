from __future__ import annotations

import csv
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from datetime import date, datetime
from pathlib import Path

from .models import (
    AnalysisSummary,
    ArticleMovementSummary,
    BehovSlinganCounts,
    BehovSlinganSummary,
    ClassifiedLocation,
    DrilldownRow,
    LocationRecord,
    PlaceUsageSummary,
    UsageDaySummary,
)
from .rules import (
    OWNER_EXCLUDED,
    OWNER_GRANNGARDEN,
    OWNER_MESTERGRUPPEN,
    OWNER_ORDER,
    STORAGE_ORDER,
    ZONE_ORDER,
    classify_location,
)

FILE_SOURCE_LOCATION = "location"
FILE_SOURCE_AUTOMATION = "automation"
FILE_SOURCE_BUFFER = "buffer"
FILE_SOURCE_PICK_LOG = "pick_log"
FILE_SOURCE_ORDER_LOG = "order_log"
FILE_SOURCE_PICK_LOCATION_LOG = "pick_location_log"
FILE_SOURCE_CUSTOMER_ORDER_DETAILS = "customer_order_details"

STATUS_FREE = "free"
STATUS_ZERO_PLOCKSALDO = "zero_plocksaldo"
STATUS_OCCUPIED = "occupied"
STATUS_ALL = "all"
STATUS_UNUSED_DAY = "unused_day"

DIMENSION_ZONE = "zone"
DIMENSION_STORAGE = "storage_form"
USAGE_DAY_MODE_PICK = "pick_day"
USAGE_DAY_MODE_ORDER = "order_day"

DRILLDOWN_STATUS_LABELS = {
    STATUS_FREE: "Ledig",
    STATUS_ZERO_PLOCKSALDO: "0 plocksaldo",
    STATUS_OCCUPIED: "Upptagen",
    STATUS_ALL: "Alla",
    STATUS_UNUSED_DAY: "Icke använd",
}


@dataclass(frozen=True)
class FileSourceDefinition:
    key: str
    prefix: str


FILE_SOURCE_DEFINITIONS = {
    FILE_SOURCE_LOCATION: FileSourceDefinition(FILE_SOURCE_LOCATION, "location-"),
    FILE_SOURCE_AUTOMATION: FileSourceDefinition(FILE_SOURCE_AUTOMATION, "v_ask_item_summary_stock_automation-"),
    FILE_SOURCE_BUFFER: FileSourceDefinition(FILE_SOURCE_BUFFER, "v_ask_article_buffertpallet-"),
    FILE_SOURCE_PICK_LOG: FileSourceDefinition(FILE_SOURCE_PICK_LOG, "v_ask_pick_log_full-"),
    FILE_SOURCE_ORDER_LOG: FileSourceDefinition(FILE_SOURCE_ORDER_LOG, "v_ask_order_log-"),
    FILE_SOURCE_PICK_LOCATION_LOG: FileSourceDefinition(FILE_SOURCE_PICK_LOCATION_LOG, "v_ask_pick_location_log-"),
    FILE_SOURCE_CUSTOMER_ORDER_DETAILS: FileSourceDefinition(
        FILE_SOURCE_CUSTOMER_ORDER_DETAILS,
        "v_ask_customer_order_details_all-",
    ),
}


class LocationAnalysisError(RuntimeError):
    """Raised when a location file cannot be loaded or interpreted."""


def _matches_prefixed_csv(path: Path, prefix: str) -> bool:
    pattern = rf"^{re.escape(prefix)}\d+\.csv$"
    return bool(re.match(pattern, path.name, flags=re.IGNORECASE))


def _normalize_place_code(value: str) -> str:
    return (value or "").strip().upper()


def _normalize_day_text(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""

    # Keep only the date portion when timestamps are included.
    date_part = raw.split()[0].split("T")[0].strip()
    digits_only = re.sub(r"\D", "", date_part)

    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y/%m/%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            parsed = datetime.strptime(date_part, fmt)
            return parsed.strftime("%Y-%m-%d")
        except ValueError:
            pass

    if len(digits_only) == 8:
        for fmt in ("%Y%m%d", "%d%m%Y"):
            try:
                parsed = datetime.strptime(digits_only, fmt)
                return parsed.strftime("%Y-%m-%d")
            except ValueError:
                pass

    return ""


def _parse_numeric(value: str) -> float:
    raw = (value or "").strip()
    if not raw:
        return 0.0
    normalized = raw.replace(" ", "").replace(",", ".")
    try:
        return float(normalized)
    except ValueError:
        return 0.0


def _determine_place_status(values: list[float] | None) -> str:
    if not values:
        return STATUS_FREE
    if all(value <= 0 for value in values):
        return STATUS_ZERO_PLOCKSALDO
    return STATUS_OCCUPIED


def _ordered_unique(values: list[str], preferred_order: list[str]) -> list[str]:
    seen = {value for value in values if value}
    ordered = [value for value in preferred_order if value in seen]
    extras = sorted(value for value in seen if value not in preferred_order)
    return ordered + extras


def discover_location_files(data_dir: Path) -> list[Path]:
    return discover_files(data_dir, FILE_SOURCE_LOCATION)


def find_latest_location_file(data_dir: Path) -> Path:
    return find_latest_file(data_dir, FILE_SOURCE_LOCATION)


def discover_automation_files(data_dir: Path) -> list[Path]:
    return discover_files(data_dir, FILE_SOURCE_AUTOMATION)


def find_latest_automation_file(data_dir: Path) -> Path:
    return find_latest_file(data_dir, FILE_SOURCE_AUTOMATION)


def discover_buffer_files(data_dir: Path) -> list[Path]:
    return discover_files(data_dir, FILE_SOURCE_BUFFER)


def find_latest_buffer_file(data_dir: Path) -> Path:
    return find_latest_file(data_dir, FILE_SOURCE_BUFFER)


def discover_pick_log_files(data_dir: Path) -> list[Path]:
    return discover_files(data_dir, FILE_SOURCE_PICK_LOG)


def find_latest_pick_log_file(data_dir: Path) -> Path:
    return find_latest_file(data_dir, FILE_SOURCE_PICK_LOG)


def discover_order_log_files(data_dir: Path) -> list[Path]:
    return discover_files(data_dir, FILE_SOURCE_ORDER_LOG)


def find_latest_order_log_file(data_dir: Path) -> Path:
    return find_latest_file(data_dir, FILE_SOURCE_ORDER_LOG)


def discover_pick_location_log_files(data_dir: Path) -> list[Path]:
    return discover_files(data_dir, FILE_SOURCE_PICK_LOCATION_LOG)


def find_latest_pick_location_log_file(data_dir: Path) -> Path:
    return find_latest_file(data_dir, FILE_SOURCE_PICK_LOCATION_LOG)


def discover_customer_order_details_files(data_dir: Path) -> list[Path]:
    return discover_files(data_dir, FILE_SOURCE_CUSTOMER_ORDER_DETAILS)


def find_latest_customer_order_details_file(data_dir: Path) -> Path:
    return find_latest_file(data_dir, FILE_SOURCE_CUSTOMER_ORDER_DETAILS)


def discover_files(data_dir: Path, source_key: str) -> list[Path]:
    definition = FILE_SOURCE_DEFINITIONS[source_key]
    if not data_dir.exists():
        return []
    files = [
        path
        for path in data_dir.iterdir()
        if path.is_file() and _matches_prefixed_csv(path, definition.prefix)
    ]
    return sorted(files, key=lambda path: path.stat().st_mtime, reverse=True)


def find_latest_file(data_dir: Path, source_key: str) -> Path:
    definition = FILE_SOURCE_DEFINITIONS[source_key]
    files = discover_files(data_dir, source_key)
    if not files:
        raise LocationAnalysisError(f"Ingen fil hittades med prefix {definition.prefix} i {data_dir}")
    return files[0]


def load_location_records(csv_path: Path) -> list[LocationRecord]:
    if not csv_path.exists():
        raise LocationAnalysisError(f"Filen finns inte: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise LocationAnalysisError(f"Filen saknar rubriker: {csv_path}")

        required_columns = {"Lagerplats", "Typ", "Detalj"}
        missing_columns = required_columns.difference(reader.fieldnames)
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise LocationAnalysisError(f"Filen saknar kolumner: {missing}")

        rows: list[LocationRecord] = []
        for raw_row in reader:
            cleaned_row = {key: (value or "").strip() for key, value in raw_row.items()}
            rows.append(
                LocationRecord(
                    lagerplats=cleaned_row.get("Lagerplats", ""),
                    typ=cleaned_row.get("Typ", ""),
                    detalj=cleaned_row.get("Detalj", ""),
                    raw=cleaned_row,
                )
            )

    return rows


def load_automation_place_values(csv_path: Path) -> dict[str, list[float]]:
    if not csv_path.exists():
        raise LocationAnalysisError(f"Automation-filen finns inte: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise LocationAnalysisError(f"Automation-filen saknar rubriker: {csv_path}")

        required_columns = {"Plockplats", "Plocksaldo"}
        missing_columns = required_columns.difference(reader.fieldnames)
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise LocationAnalysisError(f"Automation-filen saknar kolumner: {missing}")

        place_values: dict[str, list[float]] = defaultdict(list)
        for raw_row in reader:
            place_code = _normalize_place_code(raw_row.get("Plockplats", ""))
            if not place_code:
                continue
            place_values[place_code].append(_parse_numeric(raw_row.get("Plocksaldo", "")))

    return dict(place_values)


def load_used_places(csv_path: Path) -> set[str]:
    return set(load_automation_place_values(csv_path).keys())


def load_buffer_used_places(csv_path: Path) -> set[str]:
    if not csv_path.exists():
        raise LocationAnalysisError(f"Buffertpallet-filen finns inte: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise LocationAnalysisError(f"Buffertpallet-filen saknar rubriker: {csv_path}")

        if "Lagerplats" not in reader.fieldnames:
            raise LocationAnalysisError("Buffertpallet-filen saknar kolumnen Lagerplats")

        used_places: set[str] = set()
        for raw_row in reader:
            place_code = _normalize_place_code(raw_row.get("Lagerplats", ""))
            if place_code:
                used_places.add(place_code)

    return used_places


@dataclass(frozen=True)
class CustomerOrderDetailRow:
    status: str
    bolag: str
    article_number: str
    article_name: str
    ordered_qty: Decimal
    order_number: str
    robot_article: str


def _clean_csv_value(value: str) -> str:
    return (value or "").strip().strip('"')


def _parse_decimal(value: str) -> Decimal:
    raw = _clean_csv_value(value).replace(" ", "").replace(",", ".")
    if not raw:
        return Decimal("0")
    try:
        return Decimal(raw)
    except InvalidOperation as exc:
        raise LocationAnalysisError(f"Kunde inte tolka numeriskt värde: {value!r}") from exc


def load_item_summary_rows(csv_path: Path) -> dict[tuple[str, str], dict[str, str]]:
    if not csv_path.exists():
        raise LocationAnalysisError(f"Automation-filen finns inte: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise LocationAnalysisError(f"Automation-filen saknar rubriker: {csv_path}")

        required_columns = {"Artikel", "Plockplats", "Bolag"}
        missing_columns = required_columns.difference(reader.fieldnames)
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise LocationAnalysisError(f"Automation-filen saknar kolumner: {missing}")

        rows: dict[tuple[str, str], dict[str, str]] = {}
        for raw_row in reader:
            row = {key: (value or "").strip() for key, value in raw_row.items()}
            article_number = row.get("Artikel", "")
            bolag = row.get("Bolag", "")
            if article_number and bolag:
                rows[(bolag, article_number)] = row

    return rows


def load_buffer_article_quantities(csv_path: Path) -> dict[tuple[str, str], list[Decimal]]:
    if not csv_path.exists():
        raise LocationAnalysisError(f"Buffertpallet-filen finns inte: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise LocationAnalysisError(f"Buffertpallet-filen saknar rubriker: {csv_path}")

        required_columns = {"Artikel", "Antal", "Bolag"}
        missing_columns = required_columns.difference(reader.fieldnames)
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise LocationAnalysisError(f"Buffertpallet-filen saknar kolumner: {missing}")

        quantities: dict[tuple[str, str], list[Decimal]] = defaultdict(list)
        for raw_row in reader:
            article_number = (raw_row.get("Artikel") or "").strip()
            bolag = (raw_row.get("Bolag") or "").strip()
            qty = _parse_decimal(raw_row.get("Antal", ""))
            if not bolag or not article_number or qty <= 0:
                continue
            quantities[(bolag, article_number)].append(qty)

    return dict(quantities)


def load_customer_order_details(csv_path: Path) -> list[CustomerOrderDetailRow]:
    if not csv_path.exists():
        raise LocationAnalysisError(f"Kundorderradsfilen finns inte: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle, delimiter="\t")
        header = next(reader, None)
        if not header:
            raise LocationAnalysisError(f"Kundorderradsfilen saknar rubriker: {csv_path}")
        if len(header) <= 27:
            raise LocationAnalysisError("Kundorderradsfilen saknar förväntade kolumner")

        rows: list[CustomerOrderDetailRow] = []
        for raw_row in reader:
            if not raw_row:
                continue
            padded_row = raw_row + [""] * max(0, 28 - len(raw_row))
            rows.append(
                CustomerOrderDetailRow(
                    status=_clean_csv_value(padded_row[0]),
                    bolag=_clean_csv_value(padded_row[24]),
                    article_number=_clean_csv_value(padded_row[5]),
                    article_name=_clean_csv_value(padded_row[6]),
                    ordered_qty=_parse_decimal(padded_row[10]),
                    order_number=_clean_csv_value(padded_row[17]),
                    robot_article=_clean_csv_value(padded_row[27]),
                )
            )

    return rows


def _build_reachable_quantities(pallet_quantities: list[Decimal], max_qty: Decimal) -> set[Decimal]:
    reachable = {Decimal("0")}
    for pallet_qty in pallet_quantities:
        additions = {
            current_qty + pallet_qty
            for current_qty in reachable
            if current_qty + pallet_qty <= max_qty
        }
        if additions:
            reachable |= additions
    return reachable


def analyze_behov_slingan(
    customer_order_csv_path: Path,
    automation_csv_path: Path,
    buffer_csv_path: Path,
) -> BehovSlinganSummary:
    item_summary_rows = load_item_summary_rows(automation_csv_path)
    buffer_quantities = load_buffer_article_quantities(buffer_csv_path)
    order_rows = load_customer_order_details(customer_order_csv_path)

    current_pick_lookup = {
        key for key, row in item_summary_rows.items() if row.get("Plockplats", "").strip()
    }

    relevant_rows: list[CustomerOrderDetailRow] = []
    max_qty_by_key: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0"))
    gg_unknown_prefix_rows = 0
    gg_unknown_prefix_articles: set[str] = set()
    gg_unknown_prefix_prefixes: set[str] = set()

    for row in order_rows:
        if row.bolag not in {"GG", "MG"}:
            continue
        if row.status not in {"30", "31"}:
            continue
        if row.robot_article != "N":
            continue
        if row.ordered_qty <= 0:
            continue

        prefix = row.order_number[:2]
        if row.bolag == "GG" and prefix not in {"TO", "PR"}:
            gg_unknown_prefix_rows += 1
            if row.article_number:
                gg_unknown_prefix_articles.add(row.article_number)
            if prefix:
                gg_unknown_prefix_prefixes.add(prefix)
            continue

        relevant_rows.append(row)
        key = (row.bolag, row.article_number)
        if row.ordered_qty > max_qty_by_key[key]:
            max_qty_by_key[key] = row.ordered_qty

    reachable_by_key: dict[tuple[str, str], set[Decimal]] = {}
    for key, max_qty in max_qty_by_key.items():
        pallet_quantities = buffer_quantities.get(key, [])
        if not pallet_quantities:
            continue
        reachable_by_key[key] = _build_reachable_quantities(pallet_quantities, max_qty)

    unique_articles_by_bucket: dict[tuple[str, str], set[str]] = defaultdict(set)
    unique_missing_by_bucket: dict[tuple[str, str], set[str]] = defaultdict(set)

    for row in relevant_rows:
        key = (row.bolag, row.article_number)
        reachable = reachable_by_key.get(key, {Decimal("0")})
        if row.ordered_qty in reachable:
            continue

        if row.bolag == "GG":
            channel = "butik" if row.order_number.startswith("TO") else "ehandel_hib"
        else:
            channel = "all"

        unique_articles_by_bucket[(row.bolag, "all")].add(row.article_number)
        unique_articles_by_bucket[(row.bolag, channel)].add(row.article_number)

        if key not in current_pick_lookup:
            unique_missing_by_bucket[(row.bolag, "all")].add(row.article_number)
            unique_missing_by_bucket[(row.bolag, channel)].add(row.article_number)

    counts: dict[tuple[str, str], BehovSlinganCounts] = {}
    for bucket_key in set(unique_articles_by_bucket) | set(unique_missing_by_bucket):
        counts[bucket_key] = BehovSlinganCounts(
            unique_articles=len(unique_articles_by_bucket.get(bucket_key, set())),
            unique_without_plockplats=len(unique_missing_by_bucket.get(bucket_key, set())),
        )

    return BehovSlinganSummary(
        source_file=customer_order_csv_path,
        generated_at=datetime.now(),
        counts=counts,
        gg_unknown_prefix_rows=gg_unknown_prefix_rows,
        gg_unknown_prefix_articles=len(gg_unknown_prefix_articles),
        gg_unknown_prefix_prefixes=tuple(sorted(gg_unknown_prefix_prefixes)),
    )


def load_order_dates(csv_path: Path) -> dict[str, str]:
    if not csv_path.exists():
        raise LocationAnalysisError(f"Orderlogg-filen finns inte: {csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise LocationAnalysisError(f"Orderlogg-filen saknar rubriker: {csv_path}")

        required_columns = {"Ordernr", "Order datum"}
        missing_columns = required_columns.difference(reader.fieldnames)
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise LocationAnalysisError(f"Orderlogg-filen saknar kolumner: {missing}")

        order_dates: dict[str, str] = {}
        for raw_row in reader:
            order_number = (raw_row.get("Ordernr") or "").strip()
            order_date = _normalize_day_text(raw_row.get("Order datum", ""))
            if not order_number:
                continue
            previous_date = order_dates.get(order_number)
            if previous_date and order_date and previous_date != order_date:
                raise LocationAnalysisError(
                    f"Order {order_number} har flera olika orderdatum i orderloggen"
                )
            order_dates[order_number] = order_date or previous_date or ""

    return order_dates


def classify_buffer_owner(location_code: str) -> str:
    normalized_code = _normalize_place_code(location_code)

    if normalized_code.startswith("L"):
        return OWNER_MESTERGRUPPEN

    if normalized_code.startswith("B"):
        return OWNER_GRANNGARDEN

    if normalized_code.startswith(("M1BR", "M2BR", "MGOLV")):
        return OWNER_MESTERGRUPPEN

    if normalized_code.startswith("ZBRAND"):
        return OWNER_GRANNGARDEN

    if normalized_code.startswith("EH"):
        return OWNER_EXCLUDED

    if normalized_code.startswith(("CD", "PGOLV", "TGOLV", "ELGOLVO", "PALLDELNING")):
        return OWNER_EXCLUDED

    return OWNER_EXCLUDED


def analyze_file(
    csv_path: Path,
    automation_csv_path: Path | None = None,
    buffer_csv_path: Path | None = None,
    pick_log_csv_path: Path | None = None,
    order_log_csv_path: Path | None = None,
    customer_order_csv_path: Path | None = None,
) -> AnalysisSummary:
    records = load_location_records(csv_path)
    pick_records = [record for record in records if record.typ == "P"]
    buffer_records = [record for record in records if record.typ == "B"]
    classified_locations = sorted(
        (classify_location(record) for record in pick_records),
        key=lambda row: (row.owner_group, row.zone, row.lagerplats),
    )

    automation_source_file = automation_csv_path or find_latest_automation_file(csv_path.parent)
    buffer_source_file = buffer_csv_path or find_latest_buffer_file(csv_path.parent)
    automation_place_values = load_automation_place_values(automation_source_file)
    used_places = set(automation_place_values.keys())
    buffer_used_places = load_buffer_used_places(buffer_source_file)
    customer_order_source_file: Path | None = None
    behov_slingan: BehovSlinganSummary | None = None
    behov_slingan_error = ""
    picklog_source_file: Path | None = None
    orderlog_source_file: Path | None = None

    owner_counts: dict[str, int] = defaultdict(int)
    owner_zone_counts: dict[tuple[str, str], int] = defaultdict(int)
    owner_storage_counts: dict[tuple[str, str], int] = defaultdict(int)
    owner_zone_used_counts: dict[tuple[str, str], int] = defaultdict(int)
    owner_storage_used_counts: dict[tuple[str, str], int] = defaultdict(int)
    owner_zone_free_counts: dict[tuple[str, str], int] = defaultdict(int)
    owner_zone_zero_counts: dict[tuple[str, str], int] = defaultdict(int)
    owner_storage_free_counts: dict[tuple[str, str], int] = defaultdict(int)
    owner_storage_zero_counts: dict[tuple[str, str], int] = defaultdict(int)
    buffer_owner_counts: dict[str, int] = defaultdict(int)
    buffer_owner_used_counts: dict[str, int] = defaultdict(int)
    exclude_reason_counts: dict[str, int] = defaultdict(int)
    drilldown_rows: list[DrilldownRow] = []
    usage_error = ""
    usage_positive_row_count = 0
    usage_matched_row_count = 0
    usage_unmatched_row_count = 0
    usage_autostore_row_count = 0
    usage_other_unmatched_row_count = 0
    usage_unique_articles = 0
    usage_unique_places = 0
    usage_owner_matched_row_counts: dict[str, int] = {}
    usage_owner_unique_articles: dict[str, int] = {}
    usage_owner_unique_places: dict[str, int] = {}
    usage_multi_place_article_count = 0
    usage_unknown_order_day_row_count = 0
    usage_pick_day_summaries: list[UsageDaySummary] = []
    usage_order_day_summaries: list[UsageDaySummary] = []
    usage_pick_day_owner_summaries: dict[str, list[UsageDaySummary]] = {}
    usage_order_day_owner_summaries: dict[str, list[UsageDaySummary]] = {}
    usage_multi_place_articles: list[ArticleMovementSummary] = []
    usage_top_places: list[PlaceUsageSummary] = []
    usage_pick_days: list[str] = []
    usage_order_days: list[str] = []
    usage_pick_day_zone_used_counts: dict[tuple[str, str, str], int] = {}
    usage_pick_day_storage_used_counts: dict[tuple[str, str, str], int] = {}
    usage_order_day_zone_used_counts: dict[tuple[str, str, str], int] = {}
    usage_order_day_storage_used_counts: dict[tuple[str, str, str], int] = {}
    usage_pick_day_used_places: dict[str, tuple[str, ...]] = {}
    usage_order_day_used_places: dict[str, tuple[str, ...]] = {}
    usage_pick_day_article_sets: dict[str, frozenset[str]] = {}
    usage_order_day_article_sets: dict[str, frozenset[str]] = {}

    included_lookup: dict[str, ClassifiedLocation] = {}

    for row in classified_locations:
        owner_counts[row.owner_group] += 1
        owner_zone_counts[(row.owner_group, row.zone)] += 1
        owner_storage_counts[(row.owner_group, row.storage_form)] += 1
        if not row.included:
            exclude_reason_counts[row.exclude_reason] += 1
            continue

        normalized_place = _normalize_place_code(row.lagerplats)
        if normalized_place and normalized_place not in included_lookup:
            included_lookup[normalized_place] = row

        status = _determine_place_status(automation_place_values.get(normalized_place))
        drilldown_rows.append(
            DrilldownRow(
                lagerplats=row.lagerplats,
                owner_group=row.owner_group,
                zone=row.zone,
                storage_form=row.storage_form,
                status=status,
            )
        )

        zone_key = (row.owner_group, row.zone)
        storage_key = (row.owner_group, row.storage_form)

        if status == STATUS_FREE:
            owner_zone_free_counts[zone_key] += 1
            owner_storage_free_counts[storage_key] += 1
        else:
            owner_zone_used_counts[zone_key] += 1
            owner_storage_used_counts[storage_key] += 1
            if status == STATUS_ZERO_PLOCKSALDO:
                owner_zone_zero_counts[zone_key] += 1
                owner_storage_zero_counts[storage_key] += 1

    matched_used_place_count = sum(1 for place_code in used_places if place_code in included_lookup)

    included_buffer_lookup: dict[str, str] = {}
    for record in buffer_records:
        owner_group = classify_buffer_owner(record.lagerplats)
        if owner_group not in {OWNER_GRANNGARDEN, OWNER_MESTERGRUPPEN}:
            continue
        normalized_place = _normalize_place_code(record.lagerplats)
        buffer_owner_counts[owner_group] += 1
        if normalized_place and normalized_place not in included_buffer_lookup:
            included_buffer_lookup[normalized_place] = owner_group

    for place_code in buffer_used_places:
        matched_owner = included_buffer_lookup.get(place_code)
        if matched_owner:
            buffer_owner_used_counts[matched_owner] += 1

    buffer_owner_free_counts = {
        owner_group: max(buffer_owner_counts.get(owner_group, 0) - buffer_owner_used_counts.get(owner_group, 0), 0)
        for owner_group in (OWNER_GRANNGARDEN, OWNER_MESTERGRUPPEN)
    }
    buffer_included_count = sum(buffer_owner_counts.values())
    buffer_excluded_count = len(buffer_records) - buffer_included_count
    free_count = sum(1 for row in drilldown_rows if row.status == STATUS_FREE)
    buffer_free_total_count = sum(buffer_owner_free_counts.values())

    try:
        customer_order_source_file = customer_order_csv_path or find_latest_customer_order_details_file(csv_path.parent)
        behov_slingan = analyze_behov_slingan(
            customer_order_source_file,
            automation_source_file,
            buffer_source_file,
        )
    except LocationAnalysisError as exc:
        behov_slingan_error = str(exc)

    try:
        picklog_source_file = pick_log_csv_path or find_latest_pick_log_file(csv_path.parent)
        orderlog_source_file = order_log_csv_path or find_latest_order_log_file(csv_path.parent)
        usage_summary = analyze_pick_usage(
            picklog_source_file,
            orderlog_source_file,
            included_lookup,
        )
        usage_positive_row_count = usage_summary["positive_row_count"]
        usage_matched_row_count = usage_summary["matched_row_count"]
        usage_unmatched_row_count = usage_summary["unmatched_row_count"]
        usage_autostore_row_count = usage_summary["autostore_row_count"]
        usage_other_unmatched_row_count = usage_summary["other_unmatched_row_count"]
        usage_unique_articles = usage_summary["unique_articles"]
        usage_unique_places = usage_summary["unique_places"]
        usage_owner_matched_row_counts = usage_summary["owner_matched_row_counts"]
        usage_owner_unique_articles = usage_summary["owner_unique_articles"]
        usage_owner_unique_places = usage_summary["owner_unique_places"]
        usage_multi_place_article_count = usage_summary["multi_place_article_count"]
        usage_unknown_order_day_row_count = usage_summary["unknown_order_day_row_count"]
        usage_pick_day_summaries = usage_summary["pick_day_summaries"]
        usage_order_day_summaries = usage_summary["order_day_summaries"]
        usage_pick_day_owner_summaries = usage_summary["pick_day_owner_summaries"]
        usage_order_day_owner_summaries = usage_summary["order_day_owner_summaries"]
        usage_multi_place_articles = usage_summary["multi_place_articles"]
        usage_top_places = usage_summary["top_places"]
        usage_pick_days = usage_summary["pick_days"]
        usage_order_days = usage_summary["order_days"]
        usage_pick_day_zone_used_counts = usage_summary["pick_day_zone_used_counts"]
        usage_pick_day_storage_used_counts = usage_summary["pick_day_storage_used_counts"]
        usage_order_day_zone_used_counts = usage_summary["order_day_zone_used_counts"]
        usage_order_day_storage_used_counts = usage_summary["order_day_storage_used_counts"]
        usage_pick_day_used_places = usage_summary["pick_day_used_places"]
        usage_order_day_used_places = usage_summary["order_day_used_places"]
        usage_pick_day_article_sets = usage_summary.get("pick_day_article_sets", {})
        usage_order_day_article_sets = usage_summary.get("order_day_article_sets", {})
    except LocationAnalysisError as exc:
        usage_error = str(exc)

    owner_groups = _ordered_unique([row.owner_group for row in classified_locations], OWNER_ORDER)
    zones = _ordered_unique([row.zone for row in classified_locations], ZONE_ORDER)
    storage_forms = _ordered_unique([row.storage_form for row in classified_locations], STORAGE_ORDER)

    return AnalysisSummary(
        source_file=csv_path,
        generated_at=datetime.now(),
        total_rows=len(records),
        pick_rows=len(pick_records),
        included_count=sum(1 for row in classified_locations if row.included),
        free_count=free_count,
        excluded_count=sum(1 for row in classified_locations if not row.included),
        classified_locations=classified_locations,
        owner_counts=dict(owner_counts),
        owner_zone_counts=dict(owner_zone_counts),
        owner_storage_counts=dict(owner_storage_counts),
        exclude_reason_counts=dict(exclude_reason_counts),
        owner_groups=owner_groups,
        zones=zones,
        storage_forms=storage_forms,
        automation_source_file=automation_source_file,
        used_place_count=len(used_places),
        matched_used_place_count=matched_used_place_count,
        owner_zone_used_counts=dict(owner_zone_used_counts),
        owner_storage_used_counts=dict(owner_storage_used_counts),
        owner_zone_free_counts=dict(owner_zone_free_counts),
        owner_zone_zero_plocksaldo_counts=dict(owner_zone_zero_counts),
        owner_storage_free_counts=dict(owner_storage_free_counts),
        owner_storage_zero_plocksaldo_counts=dict(owner_storage_zero_counts),
        drilldown_rows=drilldown_rows,
        buffer_source_file=buffer_source_file,
        buffer_total_count=len(buffer_records),
        buffer_included_count=buffer_included_count,
        buffer_free_total_count=buffer_free_total_count,
        buffer_excluded_count=buffer_excluded_count,
        buffer_owner_counts=dict(buffer_owner_counts),
        buffer_owner_used_counts=dict(buffer_owner_used_counts),
        buffer_owner_free_counts=buffer_owner_free_counts,
        customer_order_source_file=customer_order_source_file,
        behov_slingan=behov_slingan,
        behov_slingan_error=behov_slingan_error,
        picklog_source_file=picklog_source_file,
        orderlog_source_file=orderlog_source_file,
        usage_error=usage_error,
        usage_positive_row_count=usage_positive_row_count,
        usage_matched_row_count=usage_matched_row_count,
        usage_unmatched_row_count=usage_unmatched_row_count,
        usage_autostore_row_count=usage_autostore_row_count,
        usage_other_unmatched_row_count=usage_other_unmatched_row_count,
        usage_unique_articles=usage_unique_articles,
        usage_unique_places=usage_unique_places,
        usage_owner_matched_row_counts=usage_owner_matched_row_counts,
        usage_owner_unique_articles=usage_owner_unique_articles,
        usage_owner_unique_places=usage_owner_unique_places,
        usage_multi_place_article_count=usage_multi_place_article_count,
        usage_unknown_order_day_row_count=usage_unknown_order_day_row_count,
        usage_pick_day_summaries=usage_pick_day_summaries,
        usage_order_day_summaries=usage_order_day_summaries,
        usage_pick_day_owner_summaries=usage_pick_day_owner_summaries,
        usage_order_day_owner_summaries=usage_order_day_owner_summaries,
        usage_multi_place_articles=usage_multi_place_articles,
        usage_top_places=usage_top_places,
        usage_pick_days=usage_pick_days,
        usage_order_days=usage_order_days,
        usage_pick_day_zone_used_counts=usage_pick_day_zone_used_counts,
        usage_pick_day_storage_used_counts=usage_pick_day_storage_used_counts,
        usage_order_day_zone_used_counts=usage_order_day_zone_used_counts,
        usage_order_day_storage_used_counts=usage_order_day_storage_used_counts,
        usage_pick_day_used_places=usage_pick_day_used_places,
        usage_order_day_used_places=usage_order_day_used_places,
        usage_pick_day_article_sets=usage_pick_day_article_sets,
        usage_order_day_article_sets=usage_order_day_article_sets,
    )


def analyze_pick_usage(
    pick_log_csv_path: Path,
    order_log_csv_path: Path,
    included_lookup: dict[str, ClassifiedLocation],
) -> dict[str, object]:
    order_dates = load_order_dates(order_log_csv_path)

    pick_day_metrics: dict[str, dict[str, object]] = {}
    order_day_metrics: dict[str, dict[str, object]] = {}
    pick_day_metrics_by_owner: dict[str, dict[str, dict[str, object]]] = defaultdict(dict)
    order_day_metrics_by_owner: dict[str, dict[str, dict[str, object]]] = defaultdict(dict)
    pick_day_used_places: dict[str, set[str]] = defaultdict(set)
    order_day_used_places: dict[str, set[str]] = defaultdict(set)
    article_metrics: dict[str, dict[str, object]] = {}
    place_metrics: dict[str, dict[str, object]] = {}

    positive_row_count = 0
    matched_row_count = 0
    unmatched_row_count = 0
    autostore_row_count = 0
    other_unmatched_row_count = 0
    unknown_order_day_row_count = 0
    matched_articles: set[str] = set()
    matched_places: set[str] = set()
    owner_matched_row_counts: dict[str, int] = {}
    owner_matched_articles: dict[str, set[str]] = {}
    owner_matched_places: dict[str, set[str]] = {}

    if not pick_log_csv_path.exists():
        raise LocationAnalysisError(f"Picklogg-filen finns inte: {pick_log_csv_path}")

    with pick_log_csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if not reader.fieldnames:
            raise LocationAnalysisError(f"Picklogg-filen saknar rubriker: {pick_log_csv_path}")

        required_columns = {"Ordernr", "Lokation", "Artikelnr", "Artikel", "Plockat", "Datum"}
        missing_columns = required_columns.difference(reader.fieldnames)
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise LocationAnalysisError(f"Picklogg-filen saknar kolumner: {missing}")

        for raw_row in reader:
            picked_qty = _parse_numeric(raw_row.get("Plockat", ""))
            if picked_qty <= 0:
                continue

            positive_row_count += 1
            place_code = _normalize_place_code(raw_row.get("Lokation", ""))
            classified = included_lookup.get(place_code)
            if not classified:
                unmatched_row_count += 1
                if place_code == "AUTOSTORE":
                    autostore_row_count += 1
                else:
                    other_unmatched_row_count += 1
                continue

            matched_row_count += 1
            owner = classified.owner_group
            owner_matched_row_counts[owner] = owner_matched_row_counts.get(owner, 0) + 1
            article_number = (raw_row.get("Artikelnr") or "").strip()
            article_name = (raw_row.get("Artikel") or "").strip()
            pick_day = _normalize_day_text(raw_row.get("Datum", ""))
            order_number = (raw_row.get("Ordernr") or "").strip()
            order_day = order_dates.get(order_number, "")

            if article_number:
                matched_articles.add(article_number)
                owner_matched_articles.setdefault(owner, set()).add(article_number)
            matched_places.add(place_code)
            owner_matched_places.setdefault(owner, set()).add(place_code)

            _update_usage_bucket(
                pick_day_metrics,
                pick_day,
                article_number,
                place_code,
                picked_qty,
            )
            _update_usage_bucket(
                pick_day_metrics_by_owner[classified.owner_group],
                pick_day,
                article_number,
                place_code,
                picked_qty,
            )
            if pick_day:
                pick_day_used_places[pick_day].add(place_code)
            if order_day:
                _update_usage_bucket(
                    order_day_metrics,
                    order_day,
                    article_number,
                    place_code,
                    picked_qty,
                )
                _update_usage_bucket(
                    order_day_metrics_by_owner[classified.owner_group],
                    order_day,
                    article_number,
                    place_code,
                    picked_qty,
                )
                order_day_used_places[order_day].add(place_code)
            else:
                unknown_order_day_row_count += 1

            article_metric = article_metrics.setdefault(
                article_number,
                {
                    "article_name": article_name,
                    "places": set(),
                    "pick_days": set(),
                    "total_picked_qty": 0.0,
                },
            )
            if article_name and not article_metric["article_name"]:
                article_metric["article_name"] = article_name
            article_metric["places"].add(place_code)
            if pick_day:
                article_metric["pick_days"].add(pick_day)
            article_metric["total_picked_qty"] += picked_qty

            place_metric = place_metrics.setdefault(
                place_code,
                {
                    "owner_group": classified.owner_group,
                    "zone": classified.zone,
                    "storage_form": classified.storage_form,
                    "row_count": 0,
                    "articles": set(),
                    "total_picked_qty": 0.0,
                    "pick_days": set(),
                },
            )
            place_metric["row_count"] += 1
            if article_number:
                place_metric["articles"].add(article_number)
            place_metric["total_picked_qty"] += picked_qty
            if pick_day:
                place_metric["pick_days"].add(pick_day)

    multi_place_articles = []
    for article_number, metric in article_metrics.items():
        places = sorted(metric["places"])
        if len(places) <= 1:
            continue
        pick_days = sorted(metric["pick_days"])
        multi_place_articles.append(
            ArticleMovementSummary(
                article_number=article_number,
                article_name=str(metric["article_name"]),
                unique_places=len(places),
                unique_pick_days=len(pick_days),
                total_picked_qty=float(metric["total_picked_qty"]),
                first_pick_day=pick_days[0] if pick_days else "",
                last_pick_day=pick_days[-1] if pick_days else "",
                places_preview=", ".join(places[:4]) + (", ..." if len(places) > 4 else ""),
            )
        )

    top_places = []
    for place_code, metric in place_metrics.items():
        pick_days = sorted(metric["pick_days"])
        top_places.append(
            PlaceUsageSummary(
                lagerplats=place_code,
                owner_group=str(metric["owner_group"]),
                zone=str(metric["zone"]),
                storage_form=str(metric["storage_form"]),
                row_count=int(metric["row_count"]),
                unique_articles=len(metric["articles"]),
                total_picked_qty=float(metric["total_picked_qty"]),
                unique_pick_days=len(pick_days),
                first_pick_day=pick_days[0] if pick_days else "",
                last_pick_day=pick_days[-1] if pick_days else "",
            )
        )

    multi_place_articles.sort(
        key=lambda row: (-row.unique_places, -row.total_picked_qty, row.article_number)
    )
    top_places.sort(
        key=lambda row: (-row.row_count, -row.total_picked_qty, row.lagerplats)
    )

    pick_days, pick_day_zone_used_counts, pick_day_storage_used_counts, pick_day_used_places_lookup = _build_daily_used_place_data(
        _filter_weekdays(pick_day_used_places),
        included_lookup,
    )
    order_days, order_day_zone_used_counts, order_day_storage_used_counts, order_day_used_places_lookup = _build_daily_used_place_data(
        _filter_weekdays(order_day_used_places),
        included_lookup,
    )

    return {
        "positive_row_count": positive_row_count,
        "matched_row_count": matched_row_count,
        "unmatched_row_count": unmatched_row_count,
        "autostore_row_count": autostore_row_count,
        "other_unmatched_row_count": other_unmatched_row_count,
        "unique_articles": len(matched_articles),
        "unique_places": len(matched_places),
        "owner_matched_row_counts": owner_matched_row_counts,
        "owner_unique_articles": {o: len(arts) for o, arts in owner_matched_articles.items()},
        "owner_unique_places": {o: len(places) for o, places in owner_matched_places.items()},
        "multi_place_article_count": len(multi_place_articles),
        "unknown_order_day_row_count": unknown_order_day_row_count,
        "pick_day_summaries": _build_usage_day_summaries(pick_day_metrics),
        "order_day_summaries": _build_usage_day_summaries(order_day_metrics),
        "pick_day_owner_summaries": _build_owner_usage_day_summaries(pick_day_metrics_by_owner),
        "order_day_owner_summaries": _build_owner_usage_day_summaries(order_day_metrics_by_owner),
        "multi_place_articles": multi_place_articles[:50],
        "top_places": top_places[:50],
        "pick_days": pick_days,
        "order_days": order_days,
        "pick_day_zone_used_counts": pick_day_zone_used_counts,
        "pick_day_storage_used_counts": pick_day_storage_used_counts,
        "order_day_zone_used_counts": order_day_zone_used_counts,
        "order_day_storage_used_counts": order_day_storage_used_counts,
        "pick_day_used_places": pick_day_used_places_lookup,
        "order_day_used_places": order_day_used_places_lookup,
        "pick_day_article_sets": _build_day_article_sets(pick_day_metrics),
        "order_day_article_sets": _build_day_article_sets(order_day_metrics),
    }


def _update_usage_bucket(
    buckets: dict[str, dict[str, object]],
    day: str,
    article_number: str,
    place_code: str,
    picked_qty: float,
) -> None:
    if not day:
        return

    bucket = buckets.setdefault(
        day,
        {
            "row_count": 0,
            "total_picked_qty": 0.0,
            "articles": set(),
            "places": set(),
            "article_place_pairs": set(),
        },
    )
    bucket["row_count"] += 1
    bucket["total_picked_qty"] += picked_qty
    if article_number:
        bucket["articles"].add(article_number)
        if place_code:
            bucket["article_place_pairs"].add((article_number, place_code))
    if place_code:
        bucket["places"].add(place_code)


def _is_weekday(day: str) -> bool:
    """Returnerar True om dag-strängen (YYYY-MM-DD) är måndag–fredag."""
    try:
        return date.fromisoformat(day).weekday() < 5
    except ValueError:
        return False


def _filter_weekdays(buckets: dict[str, object]) -> dict[str, object]:
    return {day: val for day, val in buckets.items() if _is_weekday(day)}


def _build_usage_day_summaries(buckets: dict[str, dict[str, object]]) -> list[UsageDaySummary]:
    summaries: list[UsageDaySummary] = []
    previous_articles: set[str] | None = None
    previous_pairs: set[tuple[str, str]] | None = None

    for day in sorted(_filter_weekdays(buckets)):
        bucket = buckets[day]
        articles = set(bucket["articles"])
        pairs = set(bucket["article_place_pairs"])

        if previous_articles is None:
            new_articles = 0
            dropped_articles = 0
            overlap_articles = 0
        else:
            new_articles = len(articles - previous_articles)
            dropped_articles = len(previous_articles - articles)
            overlap_articles = len(articles & previous_articles)

        if previous_pairs is None:
            new_pairs = 0
            dropped_pairs = 0
            overlap_pairs = 0
        else:
            new_pairs = len(pairs - previous_pairs)
            dropped_pairs = len(previous_pairs - pairs)
            overlap_pairs = len(pairs & previous_pairs)

        summaries.append(
            UsageDaySummary(
                day=day,
                row_count=int(bucket["row_count"]),
                total_picked_qty=float(bucket["total_picked_qty"]),
                unique_articles=len(articles),
                unique_places=len(bucket["places"]),
                new_articles=new_articles,
                dropped_articles=dropped_articles,
                overlap_articles=overlap_articles,
                new_article_place_pairs=new_pairs,
                dropped_article_place_pairs=dropped_pairs,
                overlap_article_place_pairs=overlap_pairs,
            )
        )

        previous_articles = articles
        previous_pairs = pairs

    return summaries


def _build_day_article_sets(buckets: dict) -> dict[str, frozenset[str]]:
    """Returnerar dict med dag → frozenset av artikelnummer (bara vardagar)."""
    return {
        day: frozenset(bucket["articles"])
        for day, bucket in buckets.items()
        if _is_weekday(day)
    }


def _build_owner_usage_day_summaries(
    owner_buckets: dict[str, dict[str, dict[str, object]]]
) -> dict[str, list[UsageDaySummary]]:
    return {
        owner_group: _build_usage_day_summaries(buckets)
        for owner_group, buckets in owner_buckets.items()
    }


def _build_daily_used_place_data(
    day_used_places: dict[str, set[str]],
    included_lookup: dict[str, ClassifiedLocation],
) -> tuple[list[str], dict[tuple[str, str, str], int], dict[tuple[str, str, str], int], dict[str, tuple[str, ...]]]:
    days = sorted(day_used_places)
    zone_counts: dict[tuple[str, str, str], int] = defaultdict(int)
    storage_counts: dict[tuple[str, str, str], int] = defaultdict(int)
    normalized_place_lookup: dict[str, tuple[str, ...]] = {}

    for day in days:
        place_codes = tuple(sorted(day_used_places[day]))
        normalized_place_lookup[day] = place_codes
        for place_code in place_codes:
            classified = included_lookup.get(place_code)
            if not classified:
                continue
            zone_counts[(day, classified.owner_group, classified.zone)] += 1
            storage_counts[(day, classified.owner_group, classified.storage_form)] += 1

    return days, dict(zone_counts), dict(storage_counts), normalized_place_lookup


def filter_locations(
    rows: list[ClassifiedLocation],
    *,
    search_text: str = "",
    owner_group: str | None = None,
    zone: str | None = None,
    storage_form: str | None = None,
) -> list[ClassifiedLocation]:
    needle = search_text.strip().lower()
    filtered: list[ClassifiedLocation] = []

    for row in rows:
        if owner_group and row.owner_group != owner_group:
            continue
        if zone and row.zone != zone:
            continue
        if storage_form and row.storage_form != storage_form:
            continue
        if needle and needle not in row.lagerplats.lower():
            continue
        filtered.append(row)

    return filtered


def filter_drilldown_rows(
    rows: list[DrilldownRow],
    *,
    search_text: str = "",
    owner_group: str | None = None,
    zone: str | None = None,
    storage_form: str | None = None,
    status: str | None = None,
) -> list[DrilldownRow]:
    needle = search_text.strip().lower()
    filtered: list[DrilldownRow] = []

    for row in rows:
        if owner_group and row.owner_group != owner_group:
            continue
        if zone and row.zone != zone:
            continue
        if storage_form and row.storage_form != storage_form:
            continue
        if status and status != STATUS_ALL and row.status != status:
            continue
        if needle and needle not in row.lagerplats.lower():
            continue
        filtered.append(row)

    return filtered


def get_drilldown_rows(
    summary: AnalysisSummary,
    *,
    owner_group: str,
    dimension: str,
    bucket_name: str,
    status: str,
    search_text: str = "",
) -> list[DrilldownRow]:
    if dimension == DIMENSION_ZONE:
        return filter_drilldown_rows(
            summary.drilldown_rows,
            search_text=search_text,
            owner_group=owner_group,
            zone=bucket_name,
            status=status,
        )

    if dimension == DIMENSION_STORAGE:
        return filter_drilldown_rows(
            summary.drilldown_rows,
            search_text=search_text,
            owner_group=owner_group,
            storage_form=bucket_name,
            status=status,
        )

    raise ValueError(f"Okänd drilldown-dimension: {dimension}")


def get_usage_day_drilldown_rows(
    summary: AnalysisSummary,
    *,
    owner_group: str,
    dimension: str,
    bucket_name: str,
    day_mode: str,
    day_value: str,
    search_text: str = "",
) -> list[DrilldownRow]:
    if day_mode == USAGE_DAY_MODE_PICK:
        used_places = set(summary.usage_pick_day_used_places.get(day_value, ()))
    elif day_mode == USAGE_DAY_MODE_ORDER:
        used_places = set(summary.usage_order_day_used_places.get(day_value, ()))
    else:
        raise ValueError(f"Okänd användningsdagtyp: {day_mode}")

    needle = search_text.strip().lower()
    rows: list[DrilldownRow] = []

    for row in summary.classified_locations:
        if not row.included:
            continue
        if row.owner_group != owner_group:
            continue
        if dimension == DIMENSION_ZONE and row.zone != bucket_name:
            continue
        if dimension == DIMENSION_STORAGE and row.storage_form != bucket_name:
            continue
        if dimension not in {DIMENSION_ZONE, DIMENSION_STORAGE}:
            raise ValueError(f"Okänd drilldown-dimension: {dimension}")
        if _normalize_place_code(row.lagerplats) in used_places:
            continue
        if needle and needle not in row.lagerplats.lower():
            continue

        rows.append(
            DrilldownRow(
                lagerplats=row.lagerplats,
                owner_group=row.owner_group,
                zone=row.zone,
                storage_form=row.storage_form,
                status=STATUS_UNUSED_DAY,
            )
        )

    return sorted(rows, key=lambda drilldown_row: drilldown_row.lagerplats)

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class LocationRecord:
    lagerplats: str
    typ: str
    detalj: str
    raw: dict[str, str] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class ClassifiedLocation:
    record: LocationRecord
    owner_group: str
    zone: str
    storage_form: str
    included: bool
    exclude_reason: str
    rule_id: str

    @property
    def lagerplats(self) -> str:
        return self.record.lagerplats

    @property
    def detalj(self) -> str:
        return self.record.detalj

    @property
    def typ(self) -> str:
        return self.record.typ


@dataclass(frozen=True)
class DrilldownRow:
    lagerplats: str
    owner_group: str
    zone: str
    storage_form: str
    status: str


@dataclass(frozen=True)
class UsageDaySummary:
    day: str
    row_count: int
    total_picked_qty: float
    unique_articles: int
    unique_places: int
    new_articles: int
    dropped_articles: int
    overlap_articles: int
    new_article_place_pairs: int
    dropped_article_place_pairs: int
    overlap_article_place_pairs: int


@dataclass(frozen=True)
class ArticleMovementSummary:
    article_number: str
    article_name: str
    unique_places: int
    unique_pick_days: int
    total_picked_qty: float
    first_pick_day: str
    last_pick_day: str
    places_preview: str


@dataclass(frozen=True)
class PlaceUsageSummary:
    lagerplats: str
    owner_group: str
    zone: str
    storage_form: str
    row_count: int
    unique_articles: int
    total_picked_qty: float
    unique_pick_days: int
    first_pick_day: str
    last_pick_day: str


@dataclass(frozen=True)
class BehovSlinganCounts:
    unique_articles: int = 0
    unique_without_plockplats: int = 0


@dataclass(frozen=True)
class BehovSlinganSummary:
    source_file: Path
    generated_at: datetime
    counts: dict[tuple[str, str], BehovSlinganCounts] = field(default_factory=dict)
    gg_unknown_prefix_rows: int = 0
    gg_unknown_prefix_articles: int = 0
    gg_unknown_prefix_prefixes: tuple[str, ...] = ()


@dataclass(frozen=True)
class AnalysisSummary:
    source_file: Path
    generated_at: datetime
    total_rows: int
    pick_rows: int
    included_count: int
    free_count: int
    excluded_count: int
    classified_locations: list[ClassifiedLocation]
    owner_counts: dict[str, int]
    owner_zone_counts: dict[tuple[str, str], int]
    owner_storage_counts: dict[tuple[str, str], int]
    exclude_reason_counts: dict[str, int]
    owner_groups: list[str]
    zones: list[str]
    storage_forms: list[str]
    automation_source_file: Path | None = None
    used_place_count: int = 0
    matched_used_place_count: int = 0
    owner_zone_used_counts: dict[tuple[str, str], int] = field(default_factory=dict)
    owner_storage_used_counts: dict[tuple[str, str], int] = field(default_factory=dict)
    owner_zone_free_counts: dict[tuple[str, str], int] = field(default_factory=dict)
    owner_zone_zero_plocksaldo_counts: dict[tuple[str, str], int] = field(default_factory=dict)
    owner_storage_free_counts: dict[tuple[str, str], int] = field(default_factory=dict)
    owner_storage_zero_plocksaldo_counts: dict[tuple[str, str], int] = field(default_factory=dict)
    drilldown_rows: list[DrilldownRow] = field(default_factory=list)
    buffer_source_file: Path | None = None
    buffer_total_count: int = 0
    buffer_included_count: int = 0
    buffer_free_total_count: int = 0
    buffer_excluded_count: int = 0
    buffer_owner_counts: dict[str, int] = field(default_factory=dict)
    buffer_owner_used_counts: dict[str, int] = field(default_factory=dict)
    buffer_owner_free_counts: dict[str, int] = field(default_factory=dict)
    customer_order_source_file: Path | None = None
    behov_slingan: BehovSlinganSummary | None = None
    behov_slingan_error: str = ""
    picklog_source_file: Path | None = None
    orderlog_source_file: Path | None = None
    usage_error: str = ""
    usage_positive_row_count: int = 0
    usage_matched_row_count: int = 0
    usage_unmatched_row_count: int = 0
    usage_autostore_row_count: int = 0
    usage_other_unmatched_row_count: int = 0
    usage_unique_articles: int = 0
    usage_unique_places: int = 0
    usage_owner_matched_row_counts: dict[str, int] = field(default_factory=dict)
    usage_owner_unique_articles: dict[str, int] = field(default_factory=dict)
    usage_owner_unique_places: dict[str, int] = field(default_factory=dict)
    usage_multi_place_article_count: int = 0
    usage_unknown_order_day_row_count: int = 0
    usage_pick_day_summaries: list[UsageDaySummary] = field(default_factory=list)
    usage_order_day_summaries: list[UsageDaySummary] = field(default_factory=list)
    usage_pick_day_owner_summaries: dict[str, list[UsageDaySummary]] = field(default_factory=dict)
    usage_order_day_owner_summaries: dict[str, list[UsageDaySummary]] = field(default_factory=dict)
    usage_multi_place_articles: list[ArticleMovementSummary] = field(default_factory=list)
    usage_top_places: list[PlaceUsageSummary] = field(default_factory=list)
    usage_pick_days: list[str] = field(default_factory=list)
    usage_order_days: list[str] = field(default_factory=list)
    usage_pick_day_zone_used_counts: dict[tuple[str, str, str], int] = field(default_factory=dict)
    usage_pick_day_storage_used_counts: dict[tuple[str, str, str], int] = field(default_factory=dict)
    usage_order_day_zone_used_counts: dict[tuple[str, str, str], int] = field(default_factory=dict)
    usage_order_day_storage_used_counts: dict[tuple[str, str, str], int] = field(default_factory=dict)
    usage_pick_day_used_places: dict[str, tuple[str, ...]] = field(default_factory=dict)
    usage_order_day_used_places: dict[str, tuple[str, ...]] = field(default_factory=dict)
    usage_pick_day_article_sets: dict[str, frozenset[str]] = field(default_factory=dict)
    usage_order_day_article_sets: dict[str, frozenset[str]] = field(default_factory=dict)

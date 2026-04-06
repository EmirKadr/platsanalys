from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from .models import AnalysisSummary, ClassifiedLocation, DrilldownRow

if TYPE_CHECKING:
    from .efficiency import ArticleCategory


def export_summary_rows(summary: AnalysisSummary, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    export_path = output_dir / f"lagerplats-sammanfattning-{_timestamp()}.csv"

    with export_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["section", "owner_group", "bucket_name", "count", "source_file", "generated_at"],
            delimiter=";",
        )
        writer.writeheader()

        generated_at = summary.generated_at.isoformat(timespec="seconds")
        source_file = str(summary.source_file)
        rows = [
            {
                "section": "TOTAL",
                "owner_group": "Alla",
                "bucket_name": "Totala rader",
                "count": summary.total_rows,
                "source_file": source_file,
                "generated_at": generated_at,
            },
            {
                "section": "TOTAL",
                "owner_group": "Alla",
                "bucket_name": "Plockplatser",
                "count": summary.pick_rows,
                "source_file": source_file,
                "generated_at": generated_at,
            },
            {
                "section": "TOTAL",
                "owner_group": "Alla",
                "bucket_name": "Inkluderade",
                "count": summary.included_count,
                "source_file": source_file,
                "generated_at": generated_at,
            },
            {
                "section": "TOTAL",
                "owner_group": "Alla",
                "bucket_name": "Exkluderade",
                "count": summary.excluded_count,
                "source_file": source_file,
                "generated_at": generated_at,
            },
        ]

        for owner_group, count in sorted(summary.owner_counts.items()):
            rows.append(
                {
                    "section": "OWNER",
                    "owner_group": owner_group,
                    "bucket_name": "Alla zoner",
                    "count": count,
                    "source_file": source_file,
                    "generated_at": generated_at,
                }
            )

        for (owner_group, zone), count in sorted(summary.owner_zone_counts.items()):
            rows.append(
                {
                    "section": "OWNER_ZONE",
                    "owner_group": owner_group,
                    "bucket_name": zone,
                    "count": count,
                    "source_file": source_file,
                    "generated_at": generated_at,
                }
            )

        for (owner_group, storage_form), count in sorted(summary.owner_storage_counts.items()):
            rows.append(
                {
                    "section": "OWNER_STORAGE",
                    "owner_group": owner_group,
                    "bucket_name": storage_form,
                    "count": count,
                    "source_file": source_file,
                    "generated_at": generated_at,
                }
            )

        for reason, count in sorted(summary.exclude_reason_counts.items()):
            rows.append(
                {
                    "section": "EXCLUDE_REASON",
                    "owner_group": "Exkluderad",
                    "bucket_name": reason,
                    "count": count,
                    "source_file": source_file,
                    "generated_at": generated_at,
                }
            )

        writer.writerows(rows)

    return export_path


def export_classified_rows(summary: AnalysisSummary, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    export_path = output_dir / f"lagerplats-klassade-rader-{_timestamp()}.csv"

    fieldnames = _classified_fieldnames(summary.classified_locations)
    with export_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter=";")
        writer.writeheader()
        for row in summary.classified_locations:
            writer.writerow(_classified_to_row(summary, row))

    return export_path


def export_drilldown_rows(
    summary: AnalysisSummary,
    rows: list[DrilldownRow],
    output_dir: Path,
    *,
    owner_group: str,
    dimension: str,
    bucket_name: str,
    status_label: str,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    export_path = output_dir / (
        f"lagerplats-drilldown-{_slugify(owner_group)}-{_slugify(dimension)}-"
        f"{_slugify(bucket_name)}-{_slugify(status_label)}-{_timestamp()}.csv"
    )

    fieldnames = [
        "source_file",
        "generated_at",
        "owner_group",
        "dimension",
        "bucket_name",
        "status_label",
        "lagerplats",
        "zon",
        "storage_form",
        "status",
    ]

    with export_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter=";")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "source_file": str(summary.source_file),
                    "generated_at": summary.generated_at.isoformat(timespec="seconds"),
                    "owner_group": owner_group,
                    "dimension": dimension,
                    "bucket_name": bucket_name,
                    "status_label": status_label,
                    "lagerplats": row.lagerplats,
                    "zon": row.zone,
                    "storage_form": row.storage_form,
                    "status": row.status,
                }
            )

    return export_path


def _classified_fieldnames(rows: list[ClassifiedLocation]) -> list[str]:
    base_fields = [
        "source_file",
        "generated_at",
        "lagerplats",
        "owner_group",
        "zon",
        "storage_form",
        "included",
        "exclude_reason",
        "rule_id",
        "Typ",
        "Detalj",
    ]

    raw_fields: list[str] = []
    if rows:
        raw_fields = sorted(
            field_name
            for field_name in rows[0].record.raw.keys()
            if field_name not in {"Lagerplats", "Typ", "Detalj"}
        )

    return base_fields + raw_fields


def _classified_to_row(summary: AnalysisSummary, row: ClassifiedLocation) -> dict[str, str]:
    export_row: dict[str, str] = {
        "source_file": str(summary.source_file),
        "generated_at": summary.generated_at.isoformat(timespec="seconds"),
        "lagerplats": row.lagerplats,
        "owner_group": row.owner_group,
        "zon": row.zone,
        "storage_form": row.storage_form,
        "included": "Ja" if row.included else "Nej",
        "exclude_reason": row.exclude_reason,
        "rule_id": row.rule_id,
        "Typ": row.typ,
        "Detalj": row.detalj,
    }

    for field_name, value in row.record.raw.items():
        if field_name in {"Lagerplats", "Typ", "Detalj"}:
            continue
        export_row[field_name] = value

    return export_row


def export_efficiency_sortiment(categories: list[ArticleCategory], owner: str, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    export_path = output_dir / f"sortiment-{_slugify(owner)}-{_timestamp()}.csv"
    fieldnames = ["article_nr", "description", "pick_location", "zone", "storage_form",
                  "category", "two_day_pct", "pick_days", "total_days", "buffer_qty", "pick_saldo"]
    with export_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter=";")
        writer.writeheader()
        for a in categories:
            writer.writerow({
                "article_nr": a.article_nr, "description": a.description,
                "pick_location": a.pick_location, "zone": a.zone, "storage_form": a.storage_form,
                "category": a.category, "two_day_pct": f"{a.two_day_pct:.1f}",
                "pick_days": a.pick_days, "total_days": a.total_days,
                "buffer_qty": a.buffer_qty, "pick_saldo": a.pick_saldo,
            })
    return export_path


def export_efficiency_move_out(articles: list[ArticleCategory], owner: str, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    export_path = output_dir / f"flytta-ut-{_slugify(owner)}-{_timestamp()}.csv"
    fieldnames = ["article_nr", "description", "pick_location", "zone", "category",
                  "two_day_pct", "buffer_qty", "pick_saldo"]
    with export_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter=";")
        writer.writeheader()
        for a in articles:
            writer.writerow({
                "article_nr": a.article_nr, "description": a.description,
                "pick_location": a.pick_location, "zone": a.zone,
                "category": a.category, "two_day_pct": f"{a.two_day_pct:.1f}",
                "buffer_qty": a.buffer_qty, "pick_saldo": a.pick_saldo,
            })
    return export_path


def export_efficiency_missing(missing: list[dict], bolag: str, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    export_path = output_dir / f"saknar-plockplats-{_slugify(bolag)}-{_timestamp()}.csv"
    fieldnames = ["article_nr", "description", "kundorder", "buffertsaldo"]
    with export_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter=";")
        writer.writeheader()
        for m in missing:
            writer.writerow({
                "article_nr": m.get("article_nr", ""), "description": m.get("description", ""),
                "kundorder": m.get("kundorder", ""), "buffertsaldo": m.get("buffertsaldo", ""),
            })
    return export_path


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _slugify(value: str) -> str:
    sanitized = "".join(char.lower() if char.isalnum() else "-" for char in value.strip())
    while "--" in sanitized:
        sanitized = sanitized.replace("--", "-")
    return sanitized.strip("-") or "value"

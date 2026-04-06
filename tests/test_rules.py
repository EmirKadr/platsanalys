from __future__ import annotations

import csv
import os
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app import SUPPORTED_UPLOAD_PREFIXES, build_matrix_data, format_capacity_triplet
from platsanalys.analysis import (
    DIMENSION_STORAGE,
    DIMENSION_ZONE,
    DRILLDOWN_STATUS_LABELS,
    FILE_SOURCE_AUTOMATION,
    FILE_SOURCE_BUFFER,
    FILE_SOURCE_CUSTOMER_ORDER_DETAILS,
    FILE_SOURCE_LOCATION,
    FILE_SOURCE_ORDER_LOG,
    FILE_SOURCE_PICK_LOG,
    analyze_file,
    analyze_behov_slingan,
    discover_automation_files,
    discover_buffer_files,
    discover_customer_order_details_files,
    discover_files,
    discover_location_files,
    discover_order_log_files,
    discover_pick_log_files,
    filter_drilldown_rows,
    find_latest_automation_file,
    find_latest_buffer_file,
    find_latest_customer_order_details_file,
    find_latest_file,
    find_latest_location_file,
    find_latest_order_log_file,
    find_latest_pick_log_file,
    get_drilldown_rows,
    get_usage_day_drilldown_rows,
    classify_buffer_owner,
    load_buffer_used_places,
    load_order_dates,
    load_used_places,
    STATUS_ALL,
    STATUS_FREE,
    STATUS_OCCUPIED,
    STATUS_UNUSED_DAY,
    STATUS_ZERO_PLOCKSALDO,
    USAGE_DAY_MODE_ORDER,
    USAGE_DAY_MODE_PICK,
)
from platsanalys.exports import export_classified_rows, export_drilldown_rows, export_summary_rows
from platsanalys.models import DrilldownRow, LocationRecord
from platsanalys.rules import (
    OWNER_EXCLUDED,
    OWNER_GRANNGARDEN,
    OWNER_MESTERGRUPPEN,
    STORAGE_HYLL,
    STORAGE_KRATTA,
    STORAGE_NA,
    STORAGE_VANLIG,
    ZONE_BRAND,
    ZONE_EH,
    ZONE_GRAV,
    ZONE_KAM,
    ZONE_UTE,
    ZONE_SK,
    ZONE_UNCLASSIFIED,
    ZONE_A,
    classify_location,
)


def make_record(lagerplats: str, typ: str = "P", detalj: str = "G") -> LocationRecord:
    return LocationRecord(
        lagerplats=lagerplats,
        typ=typ,
        detalj=detalj,
        raw={"Lagerplats": lagerplats, "Typ": typ, "Detalj": detalj},
    )


class ClassificationRuleTests(unittest.TestCase):
    def assert_classification(
        self,
        location_code: str,
        *,
        owner_group: str,
        zone: str,
        storage_form: str,
        included: bool = True,
    ) -> None:
        result = classify_location(make_record(location_code))
        self.assertEqual(owner_group, result.owner_group)
        self.assertEqual(zone, result.zone)
        self.assertEqual(storage_form, result.storage_form)
        self.assertEqual(included, result.included)

    def test_aa_boundaries(self) -> None:
        self.assert_classification("AA03A", owner_group=OWNER_GRANNGARDEN, zone=ZONE_A, storage_form=STORAGE_KRATTA)
        self.assert_classification("AA14C", owner_group=OWNER_GRANNGARDEN, zone=ZONE_A, storage_form=STORAGE_KRATTA)
        self.assert_classification("AA15", owner_group=OWNER_GRANNGARDEN, zone=ZONE_A, storage_form=STORAGE_NA)
        self.assert_classification("AA22", owner_group=OWNER_GRANNGARDEN, zone=ZONE_A, storage_form=STORAGE_NA)
        self.assert_classification("AA23", owner_group=OWNER_GRANNGARDEN, zone=ZONE_GRAV, storage_form=STORAGE_NA)
        self.assert_classification("AA69", owner_group=OWNER_GRANNGARDEN, zone=ZONE_GRAV, storage_form=STORAGE_NA)
        self.assert_classification("AA70", owner_group=OWNER_GRANNGARDEN, zone=ZONE_A, storage_form=STORAGE_NA)
        self.assert_classification("AA75", owner_group=OWNER_GRANNGARDEN, zone=ZONE_A, storage_form=STORAGE_NA)

    def test_granngarden_special_rules(self) -> None:
        self.assert_classification("BA01011", owner_group=OWNER_EXCLUDED, zone=ZONE_UNCLASSIFIED, storage_form=STORAGE_NA, included=False)
        self.assert_classification("EXPLO01", owner_group=OWNER_GRANNGARDEN, zone=ZONE_BRAND, storage_form=STORAGE_NA)
        self.assert_classification("BN01012A", owner_group=OWNER_GRANNGARDEN, zone=ZONE_EH, storage_form=STORAGE_HYLL)
        self.assert_classification("BN01013", owner_group=OWNER_GRANNGARDEN, zone=ZONE_EH, storage_form=STORAGE_VANLIG)
        self.assert_classification("SK10", owner_group=OWNER_GRANNGARDEN, zone=ZONE_SK, storage_form=STORAGE_NA)
        self.assert_classification("KAM01", owner_group=OWNER_GRANNGARDEN, zone=ZONE_KAM, storage_form=STORAGE_NA)
        self.assert_classification("UTE11", owner_group=OWNER_GRANNGARDEN, zone=ZONE_UTE, storage_form=STORAGE_NA)

    def test_mestergruppen_rules(self) -> None:
        self.assert_classification("MBR07011", owner_group=OWNER_MESTERGRUPPEN, zone=ZONE_BRAND, storage_form=STORAGE_VANLIG)
        self.assert_classification("M2BR07012A", owner_group=OWNER_MESTERGRUPPEN, zone=ZONE_BRAND, storage_form=STORAGE_HYLL)
        self.assert_classification("MGOLV10", owner_group=OWNER_MESTERGRUPPEN, zone=ZONE_SK, storage_form=STORAGE_VANLIG)
        self.assert_classification("MLIST002A", owner_group=OWNER_MESTERGRUPPEN, zone=ZONE_SK, storage_form=STORAGE_HYLL)
        self.assert_classification("LA03012A", owner_group=OWNER_MESTERGRUPPEN, zone=ZONE_A, storage_form=STORAGE_HYLL)

    def test_unmatched_is_excluded(self) -> None:
        self.assert_classification("SPECIAL 1", owner_group=OWNER_EXCLUDED, zone=ZONE_UNCLASSIFIED, storage_form=STORAGE_NA, included=False)

    def test_buffer_owner_rules(self) -> None:
        self.assertEqual(OWNER_MESTERGRUPPEN, classify_buffer_owner("LA03012A"))
        self.assertEqual(OWNER_GRANNGARDEN, classify_buffer_owner("BA01013"))
        self.assertEqual(OWNER_MESTERGRUPPEN, classify_buffer_owner("M1BR01014"))
        self.assertEqual(OWNER_MESTERGRUPPEN, classify_buffer_owner("M2BR01014"))
        self.assertEqual(OWNER_MESTERGRUPPEN, classify_buffer_owner("MGOLV128"))
        self.assertEqual(OWNER_GRANNGARDEN, classify_buffer_owner("ZBRAND01014"))
        self.assertEqual(OWNER_EXCLUDED, classify_buffer_owner("EH01012"))
        self.assertEqual(OWNER_EXCLUDED, classify_buffer_owner("CD01"))
        self.assertEqual(OWNER_EXCLUDED, classify_buffer_owner("PGOLV1"))
        self.assertEqual(OWNER_EXCLUDED, classify_buffer_owner("TGOLV1"))
        self.assertEqual(OWNER_EXCLUDED, classify_buffer_owner("ELGOLVO2"))
        self.assertEqual(OWNER_EXCLUDED, classify_buffer_owner("PALLDELNING"))
        self.assertEqual(OWNER_EXCLUDED, classify_buffer_owner("OKAND1"))

    def test_drilldown_filtering_helpers(self) -> None:
        rows = [
            DrilldownRow("AA23", OWNER_GRANNGARDEN, ZONE_GRAV, STORAGE_NA, STATUS_FREE),
            DrilldownRow("BN01013", OWNER_GRANNGARDEN, ZONE_EH, STORAGE_VANLIG, STATUS_ZERO_PLOCKSALDO),
            DrilldownRow("LA03012A", OWNER_MESTERGRUPPEN, ZONE_A, STORAGE_HYLL, STATUS_OCCUPIED),
        ]

        filtered = filter_drilldown_rows(rows, owner_group=OWNER_GRANNGARDEN, status=STATUS_ZERO_PLOCKSALDO)
        self.assertEqual(["BN01013"], [row.lagerplats for row in filtered])
        self.assertEqual("Ledig", DRILLDOWN_STATUS_LABELS[STATUS_FREE])


class AnalysisPipelineTests(unittest.TestCase):
    def test_prefix_based_file_discovery_ignores_wrong_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            tmp_dir = Path(tmp_dir_name)
            valid_location = tmp_dir / "location-20260102000000.csv"
            invalid_location = tmp_dir / "location-backup.csv"
            valid_automation = tmp_dir / "v_ask_item_summary_stock_automation-20260102000000.csv"
            invalid_automation = tmp_dir / "v_ask_item_summary_stock_automation-old.csv"
            valid_buffer = tmp_dir / "v_ask_article_buffertpallet-20260102000000.csv"
            invalid_buffer = tmp_dir / "v_ask_article_buffertpallet-copy.csv"
            valid_pick_log = tmp_dir / "v_ask_pick_log_full-20260102000000.csv"
            invalid_pick_log = tmp_dir / "v_ask_pick_log_full-copy.csv"
            valid_order_log = tmp_dir / "v_ask_order_log-20260102000000.csv"
            invalid_order_log = tmp_dir / "v_ask_order_log-copy.csv"
            valid_customer_orders = tmp_dir / "v_ask_customer_order_details_all-20260102000000.csv"
            invalid_customer_orders = tmp_dir / "v_ask_customer_order_details_all-copy.csv"

            for path in [
                valid_location,
                invalid_location,
                valid_automation,
                invalid_automation,
                valid_buffer,
                invalid_buffer,
                valid_pick_log,
                invalid_pick_log,
                valid_order_log,
                invalid_order_log,
                valid_customer_orders,
                invalid_customer_orders,
            ]:
                path.write_text("header\n", encoding="utf-8")

            self.assertEqual([valid_location], discover_location_files(tmp_dir))
            self.assertEqual([valid_automation], discover_automation_files(tmp_dir))
            self.assertEqual([valid_buffer], discover_buffer_files(tmp_dir))
            self.assertEqual([valid_pick_log], discover_pick_log_files(tmp_dir))
            self.assertEqual([valid_order_log], discover_order_log_files(tmp_dir))
            self.assertEqual([valid_customer_orders], discover_customer_order_details_files(tmp_dir))
            self.assertEqual(valid_location, find_latest_file(tmp_dir, FILE_SOURCE_LOCATION))
            self.assertEqual(valid_automation, find_latest_file(tmp_dir, FILE_SOURCE_AUTOMATION))
            self.assertEqual(valid_buffer, find_latest_file(tmp_dir, FILE_SOURCE_BUFFER))
            self.assertEqual(valid_pick_log, find_latest_file(tmp_dir, FILE_SOURCE_PICK_LOG))
            self.assertEqual(valid_order_log, find_latest_file(tmp_dir, FILE_SOURCE_ORDER_LOG))
            self.assertEqual(valid_customer_orders, find_latest_file(tmp_dir, FILE_SOURCE_CUSTOMER_ORDER_DETAILS))
            self.assertEqual(valid_customer_orders, find_latest_customer_order_details_file(tmp_dir))
            self.assertEqual([valid_location], discover_files(tmp_dir, FILE_SOURCE_LOCATION))
            self.assertIn("v_ask_customer_order_details_all-", SUPPORTED_UPLOAD_PREFIXES)

    def test_latest_file_selection_and_typ_filter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            tmp_dir = Path(tmp_dir_name)
            older_file = tmp_dir / "location-20260101000000.csv"
            newer_file = tmp_dir / "location-20260102000000.csv"
            older_automation = tmp_dir / "v_ask_item_summary_stock_automation-20260101000000.csv"
            newer_automation = tmp_dir / "v_ask_item_summary_stock_automation-20260102000000.csv"
            older_buffer = tmp_dir / "v_ask_article_buffertpallet-20260101000000.csv"
            newer_buffer = tmp_dir / "v_ask_article_buffertpallet-20260102000000.csv"
            older_pick_log = tmp_dir / "v_ask_pick_log_full-20260101000000.csv"
            newer_pick_log = tmp_dir / "v_ask_pick_log_full-20260102000000.csv"
            older_order_log = tmp_dir / "v_ask_order_log-20260101000000.csv"
            newer_order_log = tmp_dir / "v_ask_order_log-20260102000000.csv"

            header = ["Lagerplats", "Typ", "Detalj", "Clearing", "X-koordinat", "Y-koordinat"]
            rows = [
                ["AA23", "P", "G", "", "", ""],
                ["BA01011", "P", "G", "", "", ""],
                ["LOTLAGER", "L", "G", "", "", ""],
                ["BA01013", "B", "G", "", "", ""],
                ["LA01013", "B", "G", "", "", ""],
                ["EH01012", "B", "G", "", "", ""],
            ]

            for path in (older_file, newer_file):
                with path.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.writer(handle, delimiter="\t")
                    writer.writerow(header)
                    writer.writerows(rows)

            older_mtime = 1_700_000_000
            newer_mtime = 1_800_000_000
            os.utime(older_file, (older_mtime, older_mtime))
            os.utime(newer_file, (newer_mtime, newer_mtime))

            for path in (older_automation, newer_automation):
                with path.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.writer(handle, delimiter="\t")
                    writer.writerow(["Plockplats", "Plocksaldo"])
                    writer.writerow(["AA23", "1"])
                    writer.writerow(["SPECIAL 1", "0"])

            for path in (older_buffer, newer_buffer):
                with path.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.writer(handle, delimiter="\t")
                    writer.writerow(["Lagerplats"])
                    writer.writerow(["BA01013"])
                    writer.writerow(["LA01013"])
                    writer.writerow(["EH01012"])

            for path in (older_pick_log, newer_pick_log):
                with path.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.writer(handle, delimiter="\t")
                    writer.writerow(["Ordernr", "Lokation", "Artikelnr", "Artikel", "Plockat", "Datum"])
                    writer.writerow(["321526", "AA23", "700110952", "Artikel A", "1", "20260102"])

            for path in (older_order_log, newer_order_log):
                with path.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.writer(handle, delimiter="\t")
                    writer.writerow(["Ordernr", "Order datum"])
                    writer.writerow(["321526", "2026-01-03"])

            os.utime(older_automation, (older_mtime, older_mtime))
            os.utime(newer_automation, (newer_mtime, newer_mtime))
            os.utime(older_buffer, (older_mtime, older_mtime))
            os.utime(newer_buffer, (newer_mtime, newer_mtime))
            os.utime(older_pick_log, (older_mtime, older_mtime))
            os.utime(newer_pick_log, (newer_mtime, newer_mtime))
            os.utime(older_order_log, (older_mtime, older_mtime))
            os.utime(newer_order_log, (newer_mtime, newer_mtime))

            discovered = discover_location_files(tmp_dir)
            self.assertEqual(newer_file, discovered[0])
            self.assertEqual(newer_file, find_latest_location_file(tmp_dir))
            discovered_automation = discover_automation_files(tmp_dir)
            self.assertEqual(newer_automation, discovered_automation[0])
            self.assertEqual(newer_automation, find_latest_automation_file(tmp_dir))
            discovered_buffer = discover_buffer_files(tmp_dir)
            self.assertEqual(newer_buffer, discovered_buffer[0])
            self.assertEqual(newer_buffer, find_latest_buffer_file(tmp_dir))
            discovered_pick_log = discover_pick_log_files(tmp_dir)
            self.assertEqual(newer_pick_log, discovered_pick_log[0])
            self.assertEqual(newer_pick_log, find_latest_pick_log_file(tmp_dir))
            discovered_order_log = discover_order_log_files(tmp_dir)
            self.assertEqual(newer_order_log, discovered_order_log[0])
            self.assertEqual(newer_order_log, find_latest_order_log_file(tmp_dir))

            summary = analyze_file(
                newer_file,
                automation_csv_path=newer_automation,
                buffer_csv_path=newer_buffer,
                pick_log_csv_path=newer_pick_log,
                order_log_csv_path=newer_order_log,
            )
            self.assertEqual(6, summary.total_rows)
            self.assertEqual(2, summary.pick_rows)
            self.assertEqual(1, summary.included_count)
            self.assertEqual(0, summary.free_count)
            self.assertEqual(1, summary.excluded_count)
            self.assertEqual(2, summary.used_place_count)
            self.assertEqual(1, summary.matched_used_place_count)
            self.assertEqual(1, summary.owner_zone_used_counts[(OWNER_GRANNGARDEN, ZONE_GRAV)])
            self.assertEqual(3, summary.buffer_total_count)
            self.assertEqual(2, summary.buffer_included_count)
            self.assertEqual(0, summary.buffer_free_total_count)
            self.assertEqual(1, summary.buffer_excluded_count)
            self.assertEqual(1, summary.usage_positive_row_count)
            self.assertEqual(1, summary.usage_matched_row_count)
            self.assertEqual(0, summary.usage_unmatched_row_count)

    def test_behov_slingan_filters_helpall_and_splits_channels(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            tmp_dir = Path(tmp_dir_name)
            automation_file = tmp_dir / "v_ask_item_summary_stock_automation-20260102000000.csv"
            buffer_file = tmp_dir / "v_ask_article_buffertpallet-20260102000000.csv"
            customer_file = tmp_dir / "v_ask_customer_order_details_all-20260102000000.csv"

            with automation_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Artikel", "Plockplats", "Bolag"])
                writer.writerow(["A500", "BA01011", "GG"])
                writer.writerow(["M200", "LA01011", "MG"])

            with buffer_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Artikel", "Antal", "Bolag"])
                writer.writerow(["A100", "15", "GG"])
                writer.writerow(["A100", "15", "GG"])
                writer.writerow(["A800", "60", "GG"])
                writer.writerow(["A900", "60", "GG"])
                writer.writerow(["A900", "60", "GG"])

            header = [f"Kolumn{i}" for i in range(28)]
            header[0] = "Status"
            header[3] = "Kund"
            header[4] = "Kund"
            header[5] = "Artikel"
            header[6] = "Artikel"
            header[10] = "Beställt"
            header[17] = "Order nr"
            header[24] = "Bolag"
            header[27] = "Robot Artikel"

            def make_order_row(
                status: str,
                article_number: str,
                article_name: str,
                ordered_qty: str,
                order_number: str,
                bolag: str,
                robot_article: str,
            ) -> list[str]:
                row = [""] * 28
                row[0] = status
                row[5] = article_number
                row[6] = article_name
                row[10] = ordered_qty
                row[17] = order_number
                row[24] = bolag
                row[27] = robot_article
                return row

            with customer_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(header)
                writer.writerow(make_order_row("31", "A100", "Helpall 15+15", "30", "TO100", "GG", "N"))
                writer.writerow(make_order_row("31", "A200", "Butik saknar plock", "5", "TO101", "GG", "N"))
                writer.writerow(make_order_row("30", "A300", "PR saknar plock", "2", "PR101", "GG", "N"))
                writer.writerow(make_order_row("30", "A400", "Robot ska bort", "1", "TO102", "GG", "Y"))
                writer.writerow(make_order_row("30", "A500", "Har plockplats", "1", "TO103", "GG", "N"))
                writer.writerow(make_order_row("30", "A700", "Okänt prefix", "4", "ZZ100", "GG", "N"))
                writer.writerow(make_order_row("30", "A800", "Två rader á 30", "30", "TO104", "GG", "N"))
                writer.writerow(make_order_row("31", "A800", "Två rader á 30", "30", "TO105", "GG", "N"))
                writer.writerow(make_order_row("31", "A900", "Helpall 60+60", "120", "TO106", "GG", "N"))
                writer.writerow(make_order_row("30", "M100", "MG saknar plock", "4", "M100", "MG", "N"))
                writer.writerow(make_order_row("31", "M200", "MG har plockplats", "10", "M101", "MG", "N"))

            summary = analyze_behov_slingan(customer_file, automation_file, buffer_file)

            gg_all = summary.counts[("GG", "all")]
            gg_butik = summary.counts[("GG", "butik")]
            gg_ehandel = summary.counts[("GG", "ehandel_hib")]
            mg_all = summary.counts[("MG", "all")]

            self.assertEqual(4, gg_all.unique_articles)
            self.assertEqual(3, gg_all.unique_without_plockplats)
            self.assertEqual(2, gg_butik.unique_without_plockplats)
            self.assertEqual(1, gg_ehandel.unique_without_plockplats)
            self.assertEqual(2, mg_all.unique_articles)
            self.assertEqual(1, mg_all.unique_without_plockplats)
            self.assertEqual(1, summary.gg_unknown_prefix_rows)
            self.assertEqual(1, summary.gg_unknown_prefix_articles)
            self.assertEqual(("ZZ",), summary.gg_unknown_prefix_prefixes)

    def test_analyze_file_includes_behov_slingan_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            tmp_dir = Path(tmp_dir_name)
            location_file = tmp_dir / "location-20260102000000.csv"
            automation_file = tmp_dir / "v_ask_item_summary_stock_automation-20260102000000.csv"
            buffer_file = tmp_dir / "v_ask_article_buffertpallet-20260102000000.csv"
            customer_file = tmp_dir / "v_ask_customer_order_details_all-20260102000000.csv"

            with location_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Lagerplats", "Typ", "Detalj"])
                writer.writerow(["AA23", "P", "G"])

            with automation_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Artikel", "Plockplats", "Bolag", "Plocksaldo"])
                writer.writerow(["A1", "", "GG", "0"])

            with buffer_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Artikel", "Antal", "Bolag", "Lagerplats"])

            header = [f"Kolumn{i}" for i in range(28)]
            header[0] = "Status"
            header[5] = "Artikel"
            header[6] = "Artikel"
            header[10] = "Beställt"
            header[17] = "Order nr"
            header[24] = "Bolag"
            header[27] = "Robot Artikel"
            row = [""] * 28
            row[0] = "30"
            row[5] = "A1"
            row[6] = "Artikel 1"
            row[10] = "3"
            row[17] = "TO100"
            row[24] = "GG"
            row[27] = "N"
            with customer_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(header)
                writer.writerow(row)

            summary = analyze_file(
                location_file,
                automation_csv_path=automation_file,
                buffer_csv_path=buffer_file,
                customer_order_csv_path=customer_file,
            )

            self.assertEqual(customer_file, summary.customer_order_source_file)
            self.assertEqual("", summary.behov_slingan_error)
            self.assertIsNotNone(summary.behov_slingan)
            self.assertEqual(1, summary.behov_slingan.counts[("GG", "all")].unique_articles)
            self.assertEqual(1, summary.behov_slingan.counts[("GG", "butik")].unique_without_plockplats)

    def test_load_used_places_normalizes_and_deduplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            tmp_dir = Path(tmp_dir_name)
            automation_file = tmp_dir / "v_ask_item_summary_stock_automation-20260102000000.csv"
            with automation_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Plockplats", "Plocksaldo"])
                writer.writerow([" aa23 ", "0"])
                writer.writerow(["AA23", "0"])
                writer.writerow(["", "0"])
                writer.writerow(["bn01013", "1"])

            self.assertEqual({"AA23", "BN01013"}, load_used_places(automation_file))

    def test_load_used_places_requires_plockplats_column(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            tmp_dir = Path(tmp_dir_name)
            automation_file = tmp_dir / "v_ask_item_summary_stock_automation-20260102000000.csv"
            with automation_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["FelKolumn", "Plocksaldo"])
                writer.writerow(["AA23", "0"])

            with self.assertRaisesRegex(RuntimeError, "Plockplats"):
                load_used_places(automation_file)

    def test_load_buffer_used_places_normalizes_and_deduplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            tmp_dir = Path(tmp_dir_name)
            buffer_file = tmp_dir / "v_ask_article_buffertpallet-20260102000000.csv"
            with buffer_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Lagerplats"])
                writer.writerow([" ba01013 "])
                writer.writerow(["BA01013"])
                writer.writerow([""])
                writer.writerow(["la01013"])

            self.assertEqual({"BA01013", "LA01013"}, load_buffer_used_places(buffer_file))

    def test_load_buffer_used_places_requires_lagerplats_column(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            tmp_dir = Path(tmp_dir_name)
            buffer_file = tmp_dir / "v_ask_article_buffertpallet-20260102000000.csv"
            with buffer_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["FelKolumn"])
                writer.writerow(["BA01013"])

            with self.assertRaisesRegex(RuntimeError, "Lagerplats"):
                load_buffer_used_places(buffer_file)

    def test_load_order_dates_normalizes_and_requires_unique_order_day(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            tmp_dir = Path(tmp_dir_name)
            order_file = tmp_dir / "v_ask_order_log-20260102000000.csv"
            with order_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Ordernr", "Order datum"])
                writer.writerow(["321526", "2026-01-03"])
                writer.writerow(["321527", "20260104"])
                writer.writerow(["321526", "2026-01-03 10:00"])

            self.assertEqual(
                {"321526": "2026-01-03", "321527": "2026-01-04"},
                load_order_dates(order_file),
            )

    def test_analysis_counts_used_places_per_zone_and_storage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            tmp_dir = Path(tmp_dir_name)
            location_file = tmp_dir / "location-20260102000000.csv"
            automation_file = tmp_dir / "v_ask_item_summary_stock_automation-20260102000000.csv"
            buffer_file = tmp_dir / "v_ask_article_buffertpallet-20260102000000.csv"

            with location_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Lagerplats", "Typ", "Detalj"])
                writer.writerow(["AA23", "P", "G"])
                writer.writerow(["AA70", "P", "G"])
                writer.writerow(["BN01013", "P", "G"])
                writer.writerow(["LA03012A", "P", "G"])
                writer.writerow(["SPECIAL 1", "P", "G"])
                writer.writerow(["BA01013", "B", "G"])
                writer.writerow(["LA01013", "B", "G"])
                writer.writerow(["EH01012", "B", "G"])
                writer.writerow(["PALLDELNING", "B", "G"])

            with automation_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Plockplats", "Plocksaldo"])
                writer.writerow(["AA23", "0"])
                writer.writerow([" aa23 ", "0"])
                writer.writerow(["bn01013", "0"])
                writer.writerow(["LA03012A", "5"])
                writer.writerow(["SPECIAL 1", "0"])
                writer.writerow(["UNKNOWN", "0"])

            with buffer_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Lagerplats"])
                writer.writerow(["BA01013"])
                writer.writerow([" ba01013 "])
                writer.writerow(["LA01013"])
                writer.writerow(["EH01012"])
                writer.writerow(["UNKNOWN"])

            summary = analyze_file(
                location_file,
                automation_csv_path=automation_file,
                buffer_csv_path=buffer_file,
            )

            self.assertEqual(5, summary.used_place_count)
            self.assertEqual(3, summary.matched_used_place_count)
            self.assertEqual(1, summary.owner_zone_used_counts[(OWNER_GRANNGARDEN, ZONE_GRAV)])
            self.assertEqual(1, summary.owner_zone_used_counts[(OWNER_GRANNGARDEN, ZONE_EH)])
            self.assertEqual(1, summary.owner_zone_used_counts[(OWNER_MESTERGRUPPEN, ZONE_A)])
            self.assertEqual(1, summary.owner_storage_used_counts[(OWNER_GRANNGARDEN, STORAGE_NA)])
            self.assertEqual(1, summary.owner_storage_used_counts[(OWNER_GRANNGARDEN, STORAGE_VANLIG)])
            self.assertEqual(1, summary.owner_storage_used_counts[(OWNER_MESTERGRUPPEN, STORAGE_HYLL)])
            self.assertEqual(1, summary.owner_zone_free_counts[(OWNER_GRANNGARDEN, ZONE_A)])
            self.assertEqual(1, summary.owner_zone_zero_plocksaldo_counts[(OWNER_GRANNGARDEN, ZONE_EH)])
            self.assertEqual(0, summary.owner_storage_free_counts.get((OWNER_MESTERGRUPPEN, STORAGE_HYLL), 0))
            self.assertEqual(0, summary.owner_storage_zero_plocksaldo_counts.get((OWNER_MESTERGRUPPEN, STORAGE_HYLL), 0))
            self.assertEqual(1, summary.free_count)
            self.assertEqual(4, summary.buffer_total_count)
            self.assertEqual(2, summary.buffer_included_count)
            self.assertEqual(2, summary.buffer_excluded_count)
            self.assertEqual(1, summary.buffer_owner_counts[OWNER_GRANNGARDEN])
            self.assertEqual(1, summary.buffer_owner_counts[OWNER_MESTERGRUPPEN])
            self.assertEqual(1, summary.buffer_owner_used_counts[OWNER_GRANNGARDEN])
            self.assertEqual(1, summary.buffer_owner_used_counts[OWNER_MESTERGRUPPEN])
            self.assertEqual(0, summary.buffer_owner_free_counts[OWNER_GRANNGARDEN])
            self.assertEqual(0, summary.buffer_owner_free_counts[OWNER_MESTERGRUPPEN])
            self.assertEqual(0, summary.buffer_free_total_count)
            self.assertEqual("0 / 0 / 1", format_capacity_triplet(1, 0, 0))
            self.assertEqual("29 / 47 / 83", format_capacity_triplet(83, 29, 18))

            free_rows = get_drilldown_rows(
                summary,
                owner_group=OWNER_GRANNGARDEN,
                dimension=DIMENSION_ZONE,
                bucket_name=ZONE_A,
                status=STATUS_FREE,
            )
            self.assertEqual(["AA70"], [row.lagerplats for row in free_rows])

            zero_rows = get_drilldown_rows(
                summary,
                owner_group=OWNER_GRANNGARDEN,
                dimension=DIMENSION_ZONE,
                bucket_name=ZONE_EH,
                status=STATUS_ZERO_PLOCKSALDO,
            )
            self.assertEqual(["BN01013"], [row.lagerplats for row in zero_rows])

            occupied_rows = get_drilldown_rows(
                summary,
                owner_group=OWNER_MESTERGRUPPEN,
                dimension=DIMENSION_STORAGE,
                bucket_name=STORAGE_HYLL,
                status=STATUS_OCCUPIED,
            )
            self.assertEqual(["LA03012A"], [row.lagerplats for row in occupied_rows])

            all_rows = get_drilldown_rows(
                summary,
                owner_group=OWNER_MESTERGRUPPEN,
                dimension=DIMENSION_STORAGE,
                bucket_name=STORAGE_HYLL,
                status=STATUS_ALL,
                search_text="LA03",
            )
            self.assertEqual(["LA03012A"], [row.lagerplats for row in all_rows])

    def test_usage_analysis_builds_pick_day_and_order_day_views(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            tmp_dir = Path(tmp_dir_name)
            location_file = tmp_dir / "location-20260102000000.csv"
            automation_file = tmp_dir / "v_ask_item_summary_stock_automation-20260102000000.csv"
            buffer_file = tmp_dir / "v_ask_article_buffertpallet-20260102000000.csv"
            pick_log_file = tmp_dir / "v_ask_pick_log_full-20260102000000.csv"
            order_log_file = tmp_dir / "v_ask_order_log-20260102000000.csv"

            with location_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Lagerplats", "Typ", "Detalj"])
                writer.writerow(["AA23", "P", "G"])
                writer.writerow(["AA70", "P", "G"])
                writer.writerow(["LA03012A", "P", "G"])
                writer.writerow(["BN01013", "P", "G"])

            with automation_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Plockplats", "Plocksaldo"])
                writer.writerow(["AA23", "1"])

            with buffer_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Lagerplats"])

            with pick_log_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Ordernr", "Lokation", "Artikelnr", "Artikel", "Plockat", "Datum"])
                writer.writerow(["O1", "AA23", "A1", "Artikel 1", "2", "20260325"])
                writer.writerow(["O2", "AA70", "A2", "Artikel 2", "1", "20260325"])
                writer.writerow(["O3", "AUTOSTORE", "A3", "Artikel 3", "5", "20260325"])
                writer.writerow(["O4", "XX999", "A4", "Artikel 4", "3", "20260325"])
                writer.writerow(["O5", "LA03012A", "A1", "Artikel 1", "4", "20260326"])
                writer.writerow(["O6", "BN01013", "A5", "Artikel 5", "0", "20260326"])
                writer.writerow(["O7", "AA23", "A1", "Artikel 1", "1", "20260326"])

            with order_log_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Ordernr", "Order datum"])
                writer.writerow(["O1", "2026-03-26"])
                writer.writerow(["O2", "2026-03-26"])
                writer.writerow(["O3", "2026-03-26"])
                writer.writerow(["O4", "2026-03-25"])
                writer.writerow(["O5", "2026-03-27"])
                writer.writerow(["O7", "2026-03-27"])

            summary = analyze_file(
                location_file,
                automation_csv_path=automation_file,
                buffer_csv_path=buffer_file,
                pick_log_csv_path=pick_log_file,
                order_log_csv_path=order_log_file,
            )

            self.assertEqual(6, summary.usage_positive_row_count)
            self.assertEqual(4, summary.usage_matched_row_count)
            self.assertEqual(2, summary.usage_unmatched_row_count)
            self.assertEqual(1, summary.usage_autostore_row_count)
            self.assertEqual(1, summary.usage_other_unmatched_row_count)
            self.assertEqual(2, summary.usage_unique_articles)
            self.assertEqual(3, summary.usage_unique_places)
            self.assertEqual(1, summary.usage_multi_place_article_count)
            self.assertEqual(0, summary.usage_unknown_order_day_row_count)

            self.assertEqual(2, len(summary.usage_pick_day_summaries))
            self.assertEqual("2026-03-25", summary.usage_pick_day_summaries[0].day)
            self.assertEqual(2, summary.usage_pick_day_summaries[0].row_count)
            self.assertEqual(2, summary.usage_pick_day_summaries[0].unique_articles)
            self.assertEqual("2026-03-26", summary.usage_pick_day_summaries[1].day)
            self.assertEqual(2, summary.usage_pick_day_summaries[1].row_count)
            self.assertEqual(0, summary.usage_pick_day_summaries[1].new_articles)
            self.assertEqual(1, summary.usage_pick_day_summaries[1].dropped_articles)
            self.assertEqual(1, summary.usage_pick_day_summaries[1].overlap_articles)
            self.assertEqual(1, summary.usage_pick_day_summaries[1].new_article_place_pairs)
            self.assertEqual(1, summary.usage_pick_day_summaries[1].dropped_article_place_pairs)
            self.assertEqual(1, summary.usage_pick_day_summaries[1].overlap_article_place_pairs)

            self.assertEqual(2, len(summary.usage_order_day_summaries))
            self.assertEqual("2026-03-26", summary.usage_order_day_summaries[0].day)
            self.assertEqual("2026-03-27", summary.usage_order_day_summaries[1].day)
            self.assertEqual(["2026-03-25", "2026-03-26"], [row.day for row in summary.usage_pick_day_owner_summaries[OWNER_GRANNGARDEN]])
            self.assertEqual(["2026-03-26"], [row.day for row in summary.usage_pick_day_owner_summaries[OWNER_MESTERGRUPPEN]])
            self.assertEqual(2, summary.usage_pick_day_owner_summaries[OWNER_GRANNGARDEN][0].unique_articles)
            self.assertEqual(1, summary.usage_pick_day_owner_summaries[OWNER_MESTERGRUPPEN][0].unique_places)
            self.assertEqual(2, summary.usage_multi_place_articles[0].unique_places)
            self.assertEqual("AA23", summary.usage_top_places[0].lagerplats)
            self.assertEqual(2, summary.usage_top_places[0].row_count)
            self.assertEqual(["2026-03-25", "2026-03-26"], summary.usage_pick_days)
            self.assertEqual(["2026-03-26", "2026-03-27"], summary.usage_order_days)
            self.assertEqual(1, summary.usage_pick_day_zone_used_counts[("2026-03-25", OWNER_GRANNGARDEN, ZONE_GRAV)])
            self.assertEqual(1, summary.usage_pick_day_zone_used_counts[("2026-03-25", OWNER_GRANNGARDEN, ZONE_A)])
            self.assertEqual(1, summary.usage_pick_day_zone_used_counts[("2026-03-26", OWNER_MESTERGRUPPEN, ZONE_A)])
            self.assertEqual(1, summary.usage_order_day_storage_used_counts[("2026-03-27", OWNER_MESTERGRUPPEN, STORAGE_HYLL)])
            self.assertEqual(("AA23", "AA70"), summary.usage_pick_day_used_places["2026-03-25"])
            self.assertEqual("Icke använd", DRILLDOWN_STATUS_LABELS[STATUS_UNUSED_DAY])

            unused_pick_day_rows = get_usage_day_drilldown_rows(
                summary,
                owner_group=OWNER_GRANNGARDEN,
                dimension=DIMENSION_ZONE,
                bucket_name=ZONE_EH,
                day_mode=USAGE_DAY_MODE_PICK,
                day_value="2026-03-25",
            )
            self.assertEqual(["BN01013"], [row.lagerplats for row in unused_pick_day_rows])

            unused_order_day_rows = get_usage_day_drilldown_rows(
                summary,
                owner_group=OWNER_GRANNGARDEN,
                dimension=DIMENSION_ZONE,
                bucket_name=ZONE_A,
                day_mode=USAGE_DAY_MODE_ORDER,
                day_value="2026-03-27",
            )
            self.assertEqual(["AA70"], [row.lagerplats for row in unused_order_day_rows])

    def test_exports_write_expected_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir_name:
            tmp_dir = Path(tmp_dir_name)
            sample_file = tmp_dir / "location-20260102000000.csv"
            automation_file = tmp_dir / "v_ask_item_summary_stock_automation-20260102000000.csv"
            buffer_file = tmp_dir / "v_ask_article_buffertpallet-20260102000000.csv"
            with sample_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Lagerplats", "Typ", "Detalj"])
                writer.writerow(["AA23", "P", "G"])
                writer.writerow(["SPECIAL 1", "P", "G"])

            with automation_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Plockplats", "Plocksaldo"])
                writer.writerow(["AA23", "0"])

            with buffer_file.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle, delimiter="\t")
                writer.writerow(["Lagerplats"])

            summary = analyze_file(
                sample_file,
                automation_csv_path=automation_file,
                buffer_csv_path=buffer_file,
            )
            summary_export = export_summary_rows(summary, tmp_dir)
            classified_export = export_classified_rows(summary, tmp_dir)
            drilldown_export = export_drilldown_rows(
                summary,
                [
                    DrilldownRow(
                        lagerplats="AA23",
                        owner_group=OWNER_GRANNGARDEN,
                        zone=ZONE_GRAV,
                        storage_form=STORAGE_NA,
                        status=STATUS_FREE,
                    )
                ],
                tmp_dir,
                owner_group=OWNER_GRANNGARDEN,
                dimension=DIMENSION_ZONE,
                bucket_name=ZONE_GRAV,
                status_label=DRILLDOWN_STATUS_LABELS[STATUS_FREE],
            )

            self.assertTrue(summary_export.exists())
            self.assertTrue(classified_export.exists())
            self.assertTrue(drilldown_export.exists())

            summary_text = summary_export.read_text(encoding="utf-8-sig")
            classified_text = classified_export.read_text(encoding="utf-8-sig")
            drilldown_text = drilldown_export.read_text(encoding="utf-8-sig")
            self.assertIn("OWNER_ZONE", summary_text)
            self.assertIn("Alla zoner", summary_text)
            self.assertIn("AA23", classified_text)
            self.assertIn("SPECIAL 1", classified_text)
            self.assertIn("zon", classified_text.splitlines()[0])
            self.assertNotIn("zone_family", classified_text.splitlines()[0])
            self.assertIn("status_label", drilldown_text.splitlines()[0])
            self.assertIn("AA23", drilldown_text)

    def test_matrix_data_hides_excluded_column_and_zero_rows(self) -> None:
        owner_groups = [OWNER_GRANNGARDEN, OWNER_MESTERGRUPPEN, OWNER_EXCLUDED]
        bucket_names = [ZONE_A, ZONE_UNCLASSIFIED]
        count_lookup = {
            (OWNER_GRANNGARDEN, ZONE_A): 10,
            (OWNER_MESTERGRUPPEN, ZONE_A): 5,
            (OWNER_EXCLUDED, ZONE_UNCLASSIFIED): 7,
        }

        visible_owners, visible_buckets = build_matrix_data(owner_groups, bucket_names, count_lookup)

        self.assertEqual([OWNER_GRANNGARDEN, OWNER_MESTERGRUPPEN], visible_owners)
        self.assertEqual([ZONE_A], visible_buckets)


if __name__ == "__main__":
    unittest.main()

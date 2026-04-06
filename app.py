from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from itertools import count
from pathlib import Path
import shutil
import threading

import flet as ft

from platsanalys.analysis import (
    DIMENSION_STORAGE,
    DIMENSION_ZONE,
    FILE_SOURCE_DEFINITIONS,
    DRILLDOWN_STATUS_LABELS,
    LocationAnalysisError,
    STATUS_ALL,
    STATUS_FREE,
    STATUS_OCCUPIED,
    STATUS_UNUSED_DAY,
    STATUS_ZERO_PLOCKSALDO,
    USAGE_DAY_MODE_ORDER,
    USAGE_DAY_MODE_PICK,
    analyze_file,
    discover_location_files,
    find_latest_automation_file,
    find_latest_buffer_file,
    find_latest_location_file,
    find_latest_order_log_file,
    find_latest_pick_location_log_file,
    find_latest_pick_log_file,
    get_drilldown_rows,
    get_usage_day_drilldown_rows,
)
from platsanalys.efficiency import (
    CATEGORY_ALDRIG,
    CATEGORY_COLORS,
    CATEGORY_KRITISK,
    CATEGORY_LAMNA,
    CATEGORY_MELLAN,
    CATEGORY_ORDER,
    CATEGORY_STANNA,
    THRESHOLD_LAMNA,
    THRESHOLD_STANNA,
    EfficiencySummary,
    analyze_efficiency,
)
from platsanalys.exports import (
    export_drilldown_rows,
    export_efficiency_sortiment,
    export_efficiency_move_out,
    export_efficiency_missing,
)
from platsanalys.models import AnalysisSummary, DrilldownRow
from platsanalys.rules import OWNER_EXCLUDED, OWNER_GRANNGARDEN, OWNER_MESTERGRUPPEN

BOLAG_GG = "GG"
BOLAG_MG = "MG"
BOLAG_BADA = "Båda"
BOLAG_OPTIONS = [BOLAG_GG, BOLAG_MG, BOLAG_BADA]

APP_TITLE = "Lagerplatsöversikt"
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
EXPORT_DIR = BASE_DIR / "exports"
SUPPORTED_UPLOAD_PREFIXES = tuple(definition.prefix for definition in FILE_SOURCE_DEFINITIONS.values())

DRILLDOWN_COMMANDS = [
    (STATUS_FREE, "Visa lediga", ft.Icons.SEARCH),
    (STATUS_ZERO_PLOCKSALDO, "Visa 0 plocksaldo", ft.Icons.HOURGLASS_EMPTY),
    (STATUS_OCCUPIED, "Visa upptagna", ft.Icons.INVENTORY_2),
    (STATUS_ALL, "Visa alla i cellen", ft.Icons.TABLE_ROWS),
]
USAGE_OWNER_FILTER_ALL = "all"


@dataclass
class DrilldownTabState:
    tab_id: str
    title: str
    owner_group: str
    dimension: str
    bucket_name: str
    status: str
    search_text: str = ""
    source: str = "overview"
    day_mode: str | None = None
    day_value: str | None = None


def build_matrix_data(
    owner_groups: list[str],
    bucket_names: list[str],
    count_lookup: dict[tuple[str, str], int],
) -> tuple[list[str], list[str]]:
    visible_owner_groups = [
        owner_group
        for owner_group in owner_groups
        if owner_group != OWNER_EXCLUDED
    ]
    visible_bucket_names = [
        bucket_name
        for bucket_name in bucket_names
        if any(count_lookup.get((owner_group, bucket_name), 0) > 0 for owner_group in visible_owner_groups)
    ]
    return visible_owner_groups, visible_bucket_names


def format_capacity_triplet(total_count: int, free_count: int, zero_count: int) -> str:
    safe_total = max(total_count, 0)
    safe_free = max(free_count, 0)
    safe_zero = max(zero_count, 0)
    return f"{safe_free} / {min(safe_free + safe_zero, safe_total)} / {safe_total}"


def format_used_total(used_count: int, total_count: int) -> str:
    safe_used = max(used_count, 0)
    safe_total = max(total_count, 0)
    return f"{safe_used} / {safe_total}"


def format_total_free(total_count: int, free_count: int) -> str:
    safe_total = max(total_count, 0)
    safe_free = max(free_count, 0)
    return f"{safe_total} ({safe_free})"


def parse_day(day_value: str) -> date:
    return datetime.strptime(day_value, "%Y-%m-%d").date()


def format_percent(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


class LagerplatsDashboard:
    def __init__(self, page: ft.Page) -> None:
        self.page = page
        self.summary: AnalysisSummary | None = None
        self.efficiency: EfficiencySummary | None = None
        self.current_file: Path | None = None
        self.active_main_view = "overview"
        self.active_usage_day_mode = "pick_day"
        self.active_bolag: str = BOLAG_GG
        self.eff_threshold_stanna: float = THRESHOLD_STANNA
        self.eff_threshold_lamna: float = THRESHOLD_LAMNA
        self.file_picker = ft.FilePicker()
        self.page.services.append(self.file_picker)
        self.usage_date_picker = ft.DatePicker(
            modal=True,
            help_text="Välj datum",
            cancel_text="Avbryt",
            confirm_text="OK",
            field_label_text="Datum",
            on_change=self._handle_usage_date_picked,
            on_dismiss=self._dismiss_usage_date_picker,
        )
        self.active_usage_date_target: tuple[str, str] | None = None

        self.file_dropdown = ft.Dropdown(
            label="Tillgängliga location-filer",
            width=520,
            dense=True,
        )
        self.file_status = ft.Text("Ingen fil laddad", size=12, color=ft.Colors.BLUE_GREY_700)

        self.buffer_summary_cards = ft.ResponsiveRow(run_spacing=12, spacing=12)
        self.summary_cards = ft.ResponsiveRow(run_spacing=12, spacing=12)
        self.zone_matrix = ft.Container()
        self.storage_matrix = ft.Container()
        self.bolag_bar = ft.Row(spacing=8)
        self.main_tab_bar = ft.Row(spacing=8)
        self.overview_section = ft.Container()
        self.usage_section = ft.Container(visible=False)
        self.behovslingan_section = ft.Container(visible=False)
        self.problemlage_section = ft.Container(visible=False)
        self.sortimentsstyrning_section = ft.Container(visible=False)
        self.dagligstyring_section = ft.Container(visible=False)
        self.usage_summary_cards = ft.ResponsiveRow(run_spacing=12, spacing=12)
        self.usage_source_info = ft.Text("", size=12, color=ft.Colors.BLUE_GREY_700)
        self.usage_error_info = ft.Text("", size=12, color=ft.Colors.RED_700)
        self.usage_mode_bar = ft.Row(spacing=8)
        self.selected_usage_pick_day: str | None = None
        self.selected_usage_order_day: str | None = None
        self.selected_usage_pick_start_day: str | None = None
        self.selected_usage_pick_end_day: str | None = None
        self.selected_usage_order_start_day: str | None = None
        self.selected_usage_order_end_day: str | None = None
        self.period_compare_mode: bool = False
        self.period_click_count: int = 0  # 0=fresh,1=A-start,2=A-klar,3=B-start,4=B-klar
        self.period_a_start: str | None = None
        self.period_a_end: str | None = None
        self.period_b_start: str | None = None
        self.period_b_end: str | None = None

        self.loading_title = ft.Text("Laddar...", size=18, weight=ft.FontWeight.W_600)
        self.loading_spinner = ft.ProgressRing(width=44, height=44, stroke_width=4)
        self.loading_log = ft.Column([], spacing=6, tight=True)
        self.loading_card = ft.Container(
            visible=True,
            padding=32,
            border_radius=16,
            bgcolor=ft.Colors.WHITE,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            content=ft.Column(
                [
                    self.loading_spinner,
                    self.loading_title,
                    self.loading_log,
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=20,
            ),
        )

        self.drilldown_tab_bar = ft.Row(scroll=ft.ScrollMode.ALWAYS, spacing=8)
        self.drilldown_content = ft.Container()
        self.drilldown_section = ft.Container(
            visible=False,
            padding=16,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            border_radius=12,
            content=ft.Column(
                [
                    ft.Text("Drilldown", size=18, weight=ft.FontWeight.W_600),
                    self.drilldown_tab_bar,
                    self.drilldown_content,
                ],
                spacing=12,
            ),
        )
        self.drilldown_tabs: list[DrilldownTabState] = []
        self.active_drilldown_tab_id: str | None = None
        self._drilldown_counter = count(1)

    def build(self) -> None:
        self.page.title = APP_TITLE
        self.page.theme_mode = ft.ThemeMode.LIGHT
        self.page.scroll = ft.ScrollMode.AUTO
        self.page.padding = 20
        self.page.window_min_width = 1200
        self.page.window_min_height = 800

        self.page.add(
            ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text(APP_TITLE, size=32, weight=ft.FontWeight.BOLD),
                            ft.Container(width=16),
                            self.bolag_bar,
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        wrap=True,
                    ),
                    ft.Container(
                        padding=16,
                        border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
                        border_radius=12,
                        bgcolor=ft.Colors.BLUE_GREY_50,
                        content=ft.Column(
                            [
                                ft.Text("Datakälla", size=18, weight=ft.FontWeight.W_600),
                                ft.Row(
                                    [
                                        self.file_dropdown,
                                        ft.FilledButton("Ladda vald fil", on_click=self._load_selected_file),
                                        ft.OutlinedButton("Ladda om senaste", on_click=self._reload_latest_file),
                                        ft.FilledTonalButton(
                                            "Ladda upp filer...",
                                            icon=ft.Icons.UPLOAD_FILE,
                                            on_click=self._pick_upload_files,
                                        ),
                                    ],
                                    wrap=True,
                                    spacing=10,
                                ),
                                self.file_status,
                            ],
                            spacing=10,
                        ),
                    ),
                    ft.Container(height=4),
                    self.main_tab_bar,
                    self.loading_card,
                    self.overview_section,
                    self.usage_section,
                    self.behovslingan_section,
                    self.problemlage_section,
                    self.sortimentsstyrning_section,
                    self.dagligstyring_section,
                    self.drilldown_section,
                ],
                spacing=16,
            )
        )

        threading.Thread(target=self._load_initial_state, daemon=True).start()

    def _load_initial_state(self) -> None:
        self.bolag_bar.controls = self._build_bolag_bar()
        self._refresh_file_dropdown()
        try:
            latest_file = find_latest_location_file(DATA_DIR)
        except LocationAnalysisError as exc:
            self.file_status.value = str(exc)
            self.page.update()
            return
        self._load_file(latest_file)

    def _refresh_file_dropdown(self, selected: Path | None = None) -> None:
        known_files = discover_location_files(DATA_DIR)
        options = []
        selected_path = str(selected) if selected else None

        if selected and selected not in known_files:
            known_files = [selected] + known_files

        for path in known_files:
            options.append(ft.dropdown.Option(key=str(path), text=path.name))

        self.file_dropdown.options = options
        self.file_dropdown.value = selected_path or (str(known_files[0]) if known_files else None)
        self.file_dropdown.disabled = not options

    def _load_selected_file(self, _: ft.ControlEvent) -> None:
        if not self.file_dropdown.value:
            self._show_message("Välj en fil först.")
            return
        path = Path(self.file_dropdown.value)
        threading.Thread(target=self._load_file, args=(path,), daemon=True).start()

    def _reload_latest_file(self, _: ft.ControlEvent) -> None:
        latest_file = find_latest_location_file(DATA_DIR)
        self._refresh_file_dropdown(selected=latest_file)
        threading.Thread(target=self._load_file, args=(latest_file,), daemon=True).start()

    async def _pick_upload_files(self, _: ft.ControlEvent) -> None:
        files = await self.file_picker.pick_files(
            allow_multiple=True,
            allowed_extensions=["csv"],
            file_type=ft.FilePickerFileType.CUSTOM,
            dialog_title="Ladda upp en eller flera CSV-filer",
        )
        if not files:
            return
        self._import_uploaded_files([Path(file.path) for file in files if file.path])

    def _show_loading(self, title: str = "Laddar...") -> None:
        self.loading_log.controls.clear()
        self.loading_title.value = title
        self.loading_spinner.visible = True
        self.loading_card.visible = True
        self.page.update()

    def _add_loading_step(self, message: str, *, done: bool = False) -> None:
        icon = ft.Icons.CHECK_CIRCLE_OUTLINE if done else ft.Icons.RADIO_BUTTON_UNCHECKED
        color = ft.Colors.GREEN_600 if done else ft.Colors.BLUE_600
        self.loading_log.controls.append(
            ft.Row(
                [
                    ft.Icon(icon, size=16, color=color),
                    ft.Text(message, size=13, color=ft.Colors.BLUE_GREY_800),
                ],
                spacing=8,
                tight=True,
            )
        )
        self.page.update()

    def _hide_loading(self) -> None:
        self.loading_spinner.visible = False
        # Byt ut sista stegets ikon till en avslutande checkmark
        if self.loading_log.controls:
            last = self.loading_log.controls[-1]
            last.controls[0] = ft.Icon(ft.Icons.CHECK_CIRCLE, size=16, color=ft.Colors.GREEN_700)
        self.loading_card.visible = False
        self.page.update()

    def _load_file(self, csv_path: Path) -> None:
        self._show_loading(f"Laddar {csv_path.name}")

        self._add_loading_step("Söker stödfiler (automation, buffert, kundorderrader)...")
        try:
            automation_file = find_latest_automation_file(DATA_DIR)
            buffer_file = find_latest_buffer_file(DATA_DIR)
        except LocationAnalysisError as exc:
            self._hide_loading()
            self.file_status.value = f"Kunde inte läsa filerna: {exc}"
            self.page.update()
            return
        self._add_loading_step("Stödfiler hittade", done=True)

        self._add_loading_step(f"Analyserar plockplatser ({csv_path.name})...")
        try:
            self.summary = analyze_file(
                csv_path,
                automation_csv_path=automation_file,
                buffer_csv_path=buffer_file,
            )
        except LocationAnalysisError as exc:
            self._hide_loading()
            self.file_status.value = f"Kunde inte läsa filerna: {exc}"
            self.page.update()
            return
        self._add_loading_step(f"{self.summary.pick_rows} plockplatser analyserade", done=True)

        # Ladda effektivitetsanalys om alla filer finns
        self.efficiency = None
        try:
            self._add_loading_step("Söker pick-logg och orderlogg...")
            pick_location_log_path = find_latest_pick_location_log_file(DATA_DIR)
            pick_log_path = find_latest_pick_log_file(DATA_DIR)
            order_log_path = find_latest_order_log_file(DATA_DIR)
            self._add_loading_step("Analyserar sortiment och rekommendationer...")
            location_records = [cl.record for cl in self.summary.classified_locations]
            self.efficiency = analyze_efficiency(
                pick_location_log_path=pick_location_log_path,
                pick_log_path=pick_log_path,
                order_log_path=order_log_path,
                item_summary_path=automation_file,
                location_records=location_records,
            )
            days = self.efficiency.total_days_in_log
            self._add_loading_step(f"Effektivitetsanalys klar – {days} dagar i loggen", done=True)
        except (LocationAnalysisError, Exception):
            self._add_loading_step("Effektivitetsdata saknas – flikarna kräver pick-logg", done=False)

        self.current_file = csv_path
        self.drilldown_tabs.clear()
        self.active_drilldown_tab_id = None
        self._refresh_file_dropdown(selected=csv_path)
        self._hide_loading()
        self._refresh_visuals()
        self._show_message(f"Laddade {csv_path.name}")

    def _import_uploaded_files(self, source_paths: list[Path]) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)

        copied_paths: list[Path] = []
        skipped_paths: list[Path] = []

        for source_path in source_paths:
            if source_path.suffix.lower() != ".csv":
                skipped_paths.append(source_path)
                continue
            if not any(source_path.name.startswith(prefix) for prefix in SUPPORTED_UPLOAD_PREFIXES):
                skipped_paths.append(source_path)
                continue

            target_path = DATA_DIR / source_path.name
            try:
                if source_path.resolve() != target_path.resolve():
                    shutil.copy2(source_path, target_path)
                copied_paths.append(target_path)
            except OSError as exc:
                self._show_message(f"Kunde inte ladda upp {source_path.name}: {exc}")
                return

        if not copied_paths and skipped_paths:
            self._show_message("Ingen fil laddades upp. Kontrollera att filerna har rätt namn.")
            return

        location_uploads = [path for path in copied_paths if path.name.startswith(FILE_SOURCE_DEFINITIONS["location"].prefix)]

        try:
            if location_uploads:
                selected_location = max(location_uploads, key=lambda path: path.stat().st_mtime)
                self._refresh_file_dropdown(selected=selected_location)
                self._load_file(selected_location)
            elif self.current_file:
                self._refresh_file_dropdown(selected=self.current_file)
                self._load_file(self.current_file)
            else:
                latest_file = find_latest_location_file(DATA_DIR)
                self._refresh_file_dropdown(selected=latest_file)
                self._load_file(latest_file)
        except LocationAnalysisError as exc:
            self._refresh_file_dropdown()
            self.file_status.value = str(exc)
            self.page.update()
            self._show_message(f"Filerna laddades upp, men ingen location-fil kunde öppnas: {exc}")
            return

        uploaded_count = len(copied_paths)
        skipped_count = len(skipped_paths)
        if skipped_count:
            self._show_message(f"Laddade upp {uploaded_count} filer. Ignorerade {skipped_count} filer med okänt namn.")
        else:
            self._show_message(f"Laddade upp {uploaded_count} filer.")

    def _refresh_visuals(self) -> None:
        if not self.summary:
            return

        self.file_status.value = (
            f"Location: {self.summary.source_file.name} | "
            f"Automation: {self.summary.automation_source_file.name if self.summary.automation_source_file else '-'} | "
            f"Buffertpallet: {self.summary.buffer_source_file.name if self.summary.buffer_source_file else '-'} | "
            f"Kundorderrader: {self.summary.customer_order_source_file.name if self.summary.customer_order_source_file else '-'} | "
            f"Picklogg: {self.summary.picklog_source_file.name if self.summary.picklog_source_file else '-'} | "
            f"Orderlogg: {self.summary.orderlog_source_file.name if self.summary.orderlog_source_file else '-'} | "
            f"Laddad: {self.summary.generated_at.strftime('%Y-%m-%d %H:%M:%S')} | "
            f"Plockplatser: {self.summary.pick_rows} | "
            f"Använda platser: {self.summary.matched_used_place_count} av {self.summary.used_place_count}"
        )
        self.buffer_summary_cards.controls = self._build_buffer_summary_cards(self.summary)
        self.summary_cards.controls = self._build_summary_cards(self.summary)
        self.zone_matrix.content = self._build_pivot_card(
            title="Zon x ägare",
            row_label="Zon",
            dimension=DIMENSION_ZONE,
            bucket_names=self.summary.zones,
            total_lookup=self.summary.owner_zone_counts,
            free_lookup=self.summary.owner_zone_free_counts,
            zero_lookup=self.summary.owner_zone_zero_plocksaldo_counts,
        )
        self.storage_matrix.content = self._build_pivot_card(
            title="Lagringsform x ägare",
            row_label="Lagringsform",
            dimension=DIMENSION_STORAGE,
            bucket_names=self.summary.storage_forms,
            total_lookup=self.summary.owner_storage_counts,
            free_lookup=self.summary.owner_storage_free_counts,
            zero_lookup=self.summary.owner_storage_zero_plocksaldo_counts,
        )
        self._sync_usage_day_selection(self.summary)
        self.bolag_bar.controls = self._build_bolag_bar()
        self.main_tab_bar.controls = self._build_main_view_tabs()
        self._rebuild_active_section()
        self.overview_section.visible = self.active_main_view == "overview"
        self.usage_section.visible = self.active_main_view == "usage"
        self.behovslingan_section.visible = self.active_main_view == "behovslingan"
        self.problemlage_section.visible = self.active_main_view == "problemlage"
        self.sortimentsstyrning_section.visible = self.active_main_view == "sortimentsstyrning"
        self.dagligstyring_section.visible = self.active_main_view == "dagligstyring"
        self._refresh_drilldown_section()
        self.page.update()

    def _build_main_view_tabs(self) -> list[ft.Control]:
        return [
            self._build_view_tab_button("Översikt", "overview"),
            self._build_view_tab_button("Användning", "usage"),
            self._build_view_tab_button("Behov Slingan", "behovslingan"),
            self._build_view_tab_button("Problemläge", "problemlage"),
            self._build_view_tab_button("Sortimentsstyrning", "sortimentsstyrning"),
            self._build_view_tab_button("Daglig styrning", "dagligstyring"),
        ]

    def _build_view_tab_button(self, label: str, view_key: str) -> ft.Control:
        active = self.active_main_view == view_key
        if active:
            return ft.FilledTonalButton(label, on_click=lambda _: self._set_main_view(view_key))
        return ft.TextButton(label, on_click=lambda _: self._set_main_view(view_key))

    def _rebuild_active_section(self) -> None:
        view = self.active_main_view
        if view == "overview":
            self.overview_section.content = self._build_overview_section()
        elif view == "usage":
            self.usage_section.content = self._build_usage_section()
        elif view == "behovslingan":
            self.behovslingan_section.content = self._build_behov_slingan_section()
        elif view == "problemlage":
            self.problemlage_section.content = self._build_problemlage_section()
        elif view == "sortimentsstyrning":
            self.sortimentsstyrning_section.content = self._build_sortimentsstyrning_section()
        elif view == "dagligstyring":
            self.dagligstyring_section.content = self._build_dagligstyring_section()

    def _set_main_view(self, view_key: str) -> None:
        self.active_main_view = view_key
        self.main_tab_bar.controls = self._build_main_view_tabs()
        self._rebuild_active_section()
        self.overview_section.visible = view_key == "overview"
        self.usage_section.visible = view_key == "usage"
        self.behovslingan_section.visible = view_key == "behovslingan"
        self.problemlage_section.visible = view_key == "problemlage"
        self.sortimentsstyrning_section.visible = view_key == "sortimentsstyrning"
        self.dagligstyring_section.visible = view_key == "dagligstyring"
        self.page.update()

    @property
    def _usage_owner_filter(self) -> str:
        """Mappar active_bolag → ägarfilter för Användning-fliken."""
        if self.active_bolag == BOLAG_GG:
            return OWNER_GRANNGARDEN
        if self.active_bolag == BOLAG_MG:
            return OWNER_MESTERGRUPPEN
        return USAGE_OWNER_FILTER_ALL

    def _build_bolag_bar(self) -> list[ft.Control]:
        controls: list[ft.Control] = [ft.Text("Bolag:", size=14, color=ft.Colors.BLUE_GREY_700)]
        for bolag in BOLAG_OPTIONS:
            active = self.active_bolag == bolag
            if active:
                controls.append(ft.FilledTonalButton(bolag, on_click=lambda _, b=bolag: self._set_active_bolag(b)))
            else:
                controls.append(ft.OutlinedButton(bolag, on_click=lambda _, b=bolag: self._set_active_bolag(b)))
        return controls

    def _set_active_bolag(self, bolag: str) -> None:
        self.active_bolag = bolag
        self.bolag_bar.controls = self._build_bolag_bar()
        if self.summary and self.active_main_view == "usage":
            self._sync_usage_day_selection(self.summary)
        self._rebuild_active_section()
        self.page.update()

    def _build_overview_section(self) -> ft.Control:
        return ft.Column(
            [
                ft.Column(
                    [
                        ft.Text("Buffertpall", size=18, weight=ft.FontWeight.W_600),
                        ft.Text(
                            "Buffertplatser visar inkluderade platser. Ägarkorten visar total (lediga).",
                            size=12,
                            color=ft.Colors.BLUE_GREY_700,
                        ),
                        self.buffer_summary_cards,
                    ],
                    spacing=8,
                ),
                ft.Container(height=4),
                self.summary_cards,
                ft.Container(
                    content=ft.ResponsiveRow(
                        [
                            ft.Container(col={"md": 12, "xl": 6}, content=self.zone_matrix),
                            ft.Container(col={"md": 12, "xl": 6}, content=self.storage_matrix),
                        ],
                        spacing=12,
                        run_spacing=12,
                    )
                ),
            ],
            spacing=16,
        )

    def _get_behov_counts(self, summary: AnalysisSummary, bolag: str, channel: str) -> tuple[int, int]:
        behov = summary.behov_slingan
        if not behov:
            return (0, 0)
        counts = behov.counts.get((bolag, channel))
        if not counts:
            return (0, 0)
        return (counts.unique_articles, counts.unique_without_plockplats)

    def _build_behov_block(self, title: str, card_specs: list[tuple[str, int | str, str]]) -> ft.Control:
        return ft.Container(
            padding=16,
            border_radius=12,
            bgcolor=ft.Colors.WHITE,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            content=ft.Column(
                [
                    ft.Text(title, size=18, weight=ft.FontWeight.W_600),
                    ft.ResponsiveRow(self._build_card_row(card_specs), spacing=12, run_spacing=12),
                ],
                spacing=12,
            ),
        )

    def _build_behov_slingan_section(self) -> ft.Control:
        summary = self.summary
        if not summary:
            return ft.Container()

        title = ft.Text("Behov Slingan", size=20, weight=ft.FontWeight.W_600)
        if summary.behov_slingan_error:
            return ft.Column(
                [
                    title,
                    self._build_empty_state(f"Behov Slingan kunde inte laddas: {summary.behov_slingan_error}"),
                ],
                spacing=12,
            )

        behov = summary.behov_slingan
        if not behov:
            return ft.Column(
                [
                    title,
                    self._build_empty_state(
                        "Ingen kundorderradsfil hittades. "
                        "Ladda upp v_ask_customer_order_details_all-*.csv för att se analys."
                    ),
                ],
                spacing=12,
            )

        info_controls: list[ft.Control] = [
            title,
            ft.Text(
                "Visar verkligt plockbehov: Status 30/31, Robot N och helpall borträknad rad för rad mot buffertpall.",
                size=12,
                color=ft.Colors.BLUE_GREY_700,
            ),
            ft.Text(
                (
                    f"Kundorderrader: {behov.source_file.name} | "
                    f"Automation: {summary.automation_source_file.name if summary.automation_source_file else '-'} | "
                    f"Buffertpallet: {summary.buffer_source_file.name if summary.buffer_source_file else '-'} | "
                    f"Genererad: {behov.generated_at.strftime('%Y-%m-%d %H:%M')}"
                ),
                size=12,
                color=ft.Colors.BLUE_GREY_700,
            ),
        ]

        if behov.gg_unknown_prefix_rows > 0 and self.active_bolag in {BOLAG_GG, BOLAG_BADA}:
            prefixes = ", ".join(behov.gg_unknown_prefix_prefixes) if behov.gg_unknown_prefix_prefixes else "-"
            info_controls.append(
                ft.Container(
                    padding=12,
                    border_radius=12,
                    bgcolor=ft.Colors.ORANGE_50,
                    border=ft.border.all(1, ft.Colors.ORANGE_100),
                    content=ft.Text(
                        (
                            f"Övriga GG-prefix hittades och räknas inte in i butik/ehandel-spliten: "
                            f"{behov.gg_unknown_prefix_rows} rader, "
                            f"{behov.gg_unknown_prefix_articles} artiklar, prefix {prefixes}."
                        ),
                        size=12,
                        color=ft.Colors.ORANGE_900,
                    ),
                )
            )

        section_blocks: list[ft.Control] = []
        if self.active_bolag in {BOLAG_GG, BOLAG_BADA}:
            gg_unique, _ = self._get_behov_counts(summary, BOLAG_GG, "all")
            _, gg_butik_missing = self._get_behov_counts(summary, BOLAG_GG, "butik")
            _, gg_ehandel_missing = self._get_behov_counts(summary, BOLAG_GG, "ehandel_hib")
            section_blocks.append(
                self._build_behov_block(
                    "Granngården",
                    [
                        ("Unika artiklar med plockbehov", gg_unique, ft.Colors.BLUE_700),
                        ("Utan plockplats till Butik", gg_butik_missing, ft.Colors.TEAL_700),
                        ("Utan plockplats till Ehandel/HIB", gg_ehandel_missing, ft.Colors.ORANGE_700),
                    ],
                )
            )

        if self.active_bolag in {BOLAG_MG, BOLAG_BADA}:
            mg_unique, mg_missing = self._get_behov_counts(summary, BOLAG_MG, "all")
            section_blocks.append(
                self._build_behov_block(
                    "Mestergruppen",
                    [
                        ("Unika artiklar med plockbehov", mg_unique, ft.Colors.BLUE_700),
                        ("Utan plockplats", mg_missing, ft.Colors.ORANGE_700),
                    ],
                )
            )

        return ft.Column(info_controls + section_blocks, spacing=16)

    def _build_usage_section(self) -> ft.Control:
        summary = self.summary
        if not summary:
            return ft.Container()

        self.usage_summary_cards.controls = self._build_usage_summary_cards(summary)
        self.usage_mode_bar.controls = [
            self._build_usage_mode_button("Plockdag", USAGE_DAY_MODE_PICK),
            self._build_usage_mode_button("Orderdag", USAGE_DAY_MODE_ORDER),
        ]
        self.usage_source_info.value = (
            f"Picklogg: {summary.picklog_source_file.name if summary.picklog_source_file else '-'} | "
            f"Orderlogg: {summary.orderlog_source_file.name if summary.orderlog_source_file else '-'} | "
            f"Okänd orderdag: {summary.usage_unknown_order_day_row_count}"
        )
        self.usage_error_info.value = summary.usage_error
        self.usage_error_info.visible = bool(summary.usage_error)

        if self.active_usage_day_mode == USAGE_DAY_MODE_PICK:
            available_days = summary.usage_pick_days
            interval_rows = self._get_usage_interval_rows(summary, USAGE_DAY_MODE_PICK)
            dropdown_label = "Välj plockdag"
            zone_used_lookup = summary.usage_pick_day_zone_used_counts
            storage_used_lookup = summary.usage_pick_day_storage_used_counts
            empty_message = "Inga plockdagar med matchade plockplatser hittades."
        else:
            available_days = summary.usage_order_days
            interval_rows = self._get_usage_interval_rows(summary, USAGE_DAY_MODE_ORDER)
            dropdown_label = "Välj orderdag"
            zone_used_lookup = summary.usage_order_day_zone_used_counts
            storage_used_lookup = summary.usage_order_day_storage_used_counts
            empty_message = "Inga orderdagar med matchade plockplatser hittades."

        interval_start, interval_end, filtered_days = self._get_usage_interval_state(
            self.active_usage_day_mode,
            available_days,
        )
        filtered_rows = self._filter_usage_rows_by_interval(interval_rows, interval_start, interval_end)
        selected_day = self._resolve_selected_day(
            self._get_usage_selected_day(self.active_usage_day_mode),
            filtered_days,
        )
        self._set_usage_selected_day_value(self.active_usage_day_mode, selected_day)

        interval_card = self._build_usage_interval_card(
            mode_key=self.active_usage_day_mode,
            available_days=available_days,
            start_day=interval_start,
            end_day=interval_end,
            rows=filtered_rows,
            selected_day=selected_day,
            total_places=self._get_usage_total_places(summary),
        )

        if not filtered_days or not selected_day:
            usage_content = ft.Column(
                [
                    interval_card,
                    self._build_empty_state(empty_message),
                ],
                spacing=12,
            )
        elif self.period_compare_mode:
            usage_content = ft.Column(
                [
                    interval_card,
                    self._build_period_comparison_card(self.active_usage_day_mode),
                ],
                spacing=12,
            )
        else:
            day_dropdown = ft.Dropdown(
                label=dropdown_label,
                value=selected_day,
                width=280,
                dense=True,
                options=[ft.dropdown.Option(key=day, text=day) for day in filtered_days],
                on_select=lambda e, mode=self.active_usage_day_mode: self._set_usage_selected_day(mode, e.control.value),
            )
            usage_content = ft.Column(
                [
                    interval_card,
                    day_dropdown,
                    ft.ResponsiveRow(
                        [
                            ft.Container(
                                col={"md": 12, "xl": 6},
                                content=self._build_usage_daily_pivot_card(
                                    title="Zon x ägare",
                                    row_label="Zon",
                                    dimension=DIMENSION_ZONE,
                                    bucket_names=summary.zones,
                                    owner_groups=self._get_usage_visible_owner_groups(summary),
                                    total_lookup=summary.owner_zone_counts,
                                    used_lookup=zone_used_lookup,
                                    day_mode=self.active_usage_day_mode,
                                    day_value=selected_day,
                                ),
                            ),
                            ft.Container(
                                col={"md": 12, "xl": 6},
                                content=self._build_usage_daily_pivot_card(
                                    title="Lagringsform x ägare",
                                    row_label="Lagringsform",
                                    dimension=DIMENSION_STORAGE,
                                    bucket_names=summary.storage_forms,
                                    owner_groups=self._get_usage_visible_owner_groups(summary),
                                    total_lookup=summary.owner_storage_counts,
                                    used_lookup=storage_used_lookup,
                                    day_mode=self.active_usage_day_mode,
                                    day_value=selected_day,
                                ),
                            ),
                        ],
                        spacing=12,
                        run_spacing=12,
                    ),
                ],
                spacing=12,
            )

        return ft.Column(
            [
                ft.Text("Användning av plockplatser", size=18, weight=ft.FontWeight.W_600),
                ft.Text(
                    "Bygger på picklogg med positivt plockat och berikar orderdag från orderloggen.",
                    size=12,
                    color=ft.Colors.BLUE_GREY_700,
                ),
                self.usage_source_info,
                self.usage_error_info,
                self.usage_summary_cards,
                self.usage_mode_bar,
                usage_content,
            ],
            spacing=12,
        )

    def _build_usage_mode_button(self, label: str, mode_key: str) -> ft.Control:
        active = self.active_usage_day_mode == mode_key
        if active:
            return ft.FilledTonalButton(label, on_click=lambda _: self._set_usage_day_mode(mode_key))
        return ft.TextButton(label, on_click=lambda _: self._set_usage_day_mode(mode_key))

    def _set_usage_day_mode(self, mode_key: str) -> None:
        self.active_usage_day_mode = mode_key
        self._reset_period_state()
        self.period_compare_mode = False
        self.usage_section.content = self._build_usage_section()
        self.page.update()

    def _sync_usage_day_selection(self, summary: AnalysisSummary) -> None:
        pick_start, pick_end, pick_filtered_days = self._get_usage_interval_state(
            USAGE_DAY_MODE_PICK,
            summary.usage_pick_days,
        )
        order_start, order_end, order_filtered_days = self._get_usage_interval_state(
            USAGE_DAY_MODE_ORDER,
            summary.usage_order_days,
        )

        self.selected_usage_pick_start_day = pick_start
        self.selected_usage_pick_end_day = pick_end
        self.selected_usage_order_start_day = order_start
        self.selected_usage_order_end_day = order_end
        self.selected_usage_pick_day = self._resolve_selected_day(
            self.selected_usage_pick_day,
            pick_filtered_days,
        )
        self.selected_usage_order_day = self._resolve_selected_day(
            self.selected_usage_order_day,
            order_filtered_days,
        )

    def _resolve_selected_day(self, current_day: str | None, available_days: list[str]) -> str | None:
        if not available_days:
            return None
        if current_day in available_days:
            return current_day
        return available_days[-1]

    def _resolve_interval_boundary(
        self,
        current_day: str | None,
        available_days: list[str],
        *,
        prefer_end: bool,
    ) -> str | None:
        if not available_days:
            return None
        minimum_day = available_days[0]
        maximum_day = available_days[-1]
        if not current_day:
            return maximum_day if prefer_end else minimum_day
        if current_day < minimum_day:
            return minimum_day
        if current_day > maximum_day:
            return maximum_day
        return current_day

    def _get_usage_interval_state(
        self,
        mode_key: str,
        available_days: list[str],
    ) -> tuple[str | None, str | None, list[str]]:
        start_day, end_day = self._get_usage_interval_values(mode_key)
        start_day = self._resolve_interval_boundary(start_day, available_days, prefer_end=False)
        end_day = self._resolve_interval_boundary(end_day, available_days, prefer_end=True)

        if start_day and end_day and start_day > end_day:
            start_day, end_day = end_day, start_day

        filtered_days = [
            day
            for day in available_days
            if (not start_day or day >= start_day) and (not end_day or day <= end_day)
        ]
        if available_days and not filtered_days:
            start_day = available_days[0]
            end_day = available_days[-1]
            filtered_days = list(available_days)

        self._set_usage_interval_values(mode_key, start_day, end_day)
        return start_day, end_day, filtered_days

    def _get_usage_interval_values(self, mode_key: str) -> tuple[str | None, str | None]:
        if mode_key == USAGE_DAY_MODE_PICK:
            return self.selected_usage_pick_start_day, self.selected_usage_pick_end_day
        return self.selected_usage_order_start_day, self.selected_usage_order_end_day

    def _set_usage_interval_values(
        self,
        mode_key: str,
        start_day: str | None,
        end_day: str | None,
    ) -> None:
        if mode_key == USAGE_DAY_MODE_PICK:
            self.selected_usage_pick_start_day = start_day
            self.selected_usage_pick_end_day = end_day
        else:
            self.selected_usage_order_start_day = start_day
            self.selected_usage_order_end_day = end_day

    def _get_usage_selected_day(self, mode_key: str) -> str | None:
        if mode_key == USAGE_DAY_MODE_PICK:
            return self.selected_usage_pick_day
        return self.selected_usage_order_day

    def _set_usage_selected_day_value(self, mode_key: str, day_value: str | None) -> None:
        if mode_key == USAGE_DAY_MODE_PICK:
            self.selected_usage_pick_day = day_value
        else:
            self.selected_usage_order_day = day_value

    def _set_usage_selected_day(self, mode_key: str, day_value: str | None) -> None:
        self._set_usage_selected_day_value(mode_key, day_value)
        self.usage_section.content = self._build_usage_section()
        self.page.update()

    def _open_usage_date_picker(self, mode_key: str, boundary: str) -> None:
        if not self.summary:
            return

        available_days = (
            self.summary.usage_pick_days
            if mode_key == USAGE_DAY_MODE_PICK
            else self.summary.usage_order_days
        )
        if not available_days:
            self._show_message("Det finns inga datum att välja i den här vyn.")
            return

        start_day, end_day, _ = self._get_usage_interval_state(mode_key, available_days)
        current_value = start_day if boundary == "start" else end_day
        fallback_value = available_days[0] if boundary == "start" else available_days[-1]

        self.active_usage_date_target = (mode_key, boundary)
        self.usage_date_picker.help_text = "Välj första datum" if boundary == "start" else "Välj sista datum"
        self.usage_date_picker.value = parse_day(current_value or fallback_value)
        self.usage_date_picker.first_date = parse_day(available_days[0])
        self.usage_date_picker.last_date = parse_day(available_days[-1])
        self.page.show_dialog(self.usage_date_picker)

    def _dismiss_usage_date_picker(self, _: ft.ControlEvent | None = None) -> None:
        self.active_usage_date_target = None

    def _handle_usage_date_picked(self, event: ft.ControlEvent) -> None:
        if not self.active_usage_date_target:
            return

        picked_value = event.control.value
        if not picked_value:
            self.active_usage_date_target = None
            return

        mode_key, boundary = self.active_usage_date_target
        self.active_usage_date_target = None
        self._set_usage_interval_boundary(mode_key, boundary, picked_value.strftime("%Y-%m-%d"))

    def _set_usage_interval_boundary(self, mode_key: str, boundary: str, day_value: str) -> None:
        summary = self.summary
        if not summary:
            return

        available_days = summary.usage_pick_days if mode_key == USAGE_DAY_MODE_PICK else summary.usage_order_days
        if not available_days:
            return

        start_day, end_day, _ = self._get_usage_interval_state(mode_key, available_days)
        if boundary == "start":
            start_day = day_value
            if end_day and start_day > end_day:
                end_day = start_day
        else:
            end_day = day_value
            if start_day and start_day > end_day:
                start_day = end_day

        self._set_usage_interval_values(mode_key, start_day, end_day)
        _, _, filtered_days = self._get_usage_interval_state(mode_key, available_days)
        selected_day = self._resolve_selected_day(self._get_usage_selected_day(mode_key), filtered_days)
        self._set_usage_selected_day_value(mode_key, selected_day)
        self.usage_section.content = self._build_usage_section()
        self.page.update()

    def _reset_usage_interval(self, mode_key: str) -> None:
        if not self.summary:
            return

        available_days = self.summary.usage_pick_days if mode_key == USAGE_DAY_MODE_PICK else self.summary.usage_order_days
        if not available_days:
            return

        self._set_usage_interval_values(mode_key, available_days[0], available_days[-1])
        self._set_usage_selected_day_value(mode_key, available_days[-1])
        self.usage_section.content = self._build_usage_section()
        self.page.update()

    def _build_usage_summary_cards(self, summary: AnalysisSummary) -> list[ft.Control]:
        if self.active_bolag == BOLAG_BADA:
            card_specs = [
                ("Plockrader > 0", summary.usage_positive_row_count, ft.Colors.BLUE_700),
                ("Matchade plockrader", summary.usage_matched_row_count, ft.Colors.GREEN_700),
                ("Unika artiklar", summary.usage_unique_articles, ft.Colors.TEAL_700),
                ("Unika plockplatser", summary.usage_unique_places, ft.Colors.ORANGE_700),
                ("AUTOSTORE", summary.usage_autostore_row_count, ft.Colors.PURPLE_700),
                ("Övriga omatchade", summary.usage_other_unmatched_row_count, ft.Colors.RED_700),
            ]
        else:
            owner = OWNER_GRANNGARDEN if self.active_bolag == BOLAG_GG else OWNER_MESTERGRUPPEN
            card_specs = [
                (
                    "Matchade plockrader",
                    summary.usage_owner_matched_row_counts.get(owner, 0),
                    ft.Colors.GREEN_700,
                ),
                (
                    "Unika artiklar",
                    summary.usage_owner_unique_articles.get(owner, 0),
                    ft.Colors.TEAL_700,
                ),
                (
                    "Unika plockplatser",
                    summary.usage_owner_unique_places.get(owner, 0),
                    ft.Colors.ORANGE_700,
                ),
            ]
        return self._build_card_row(card_specs)

    def _build_summary_cards(self, summary: AnalysisSummary) -> list[ft.Control]:
        granngarden_free = self._sum_owner_free_counts(summary.owner_zone_free_counts, OWNER_GRANNGARDEN)
        mestergruppen_free = self._sum_owner_free_counts(summary.owner_zone_free_counts, OWNER_MESTERGRUPPEN)
        card_specs = [
            ("Plockplatser", summary.included_count, ft.Colors.BLUE_700),
            (
                "Granngården",
                format_total_free(summary.owner_counts.get(OWNER_GRANNGARDEN, 0), granngarden_free),
                ft.Colors.TEAL_700,
            ),
            (
                "Mestergruppen",
                format_total_free(summary.owner_counts.get(OWNER_MESTERGRUPPEN, 0), mestergruppen_free),
                ft.Colors.ORANGE_700,
            ),
            ("Exkluderade", summary.owner_counts.get(OWNER_EXCLUDED, 0), ft.Colors.RED_700),
        ]
        return self._build_card_row(card_specs)

    def _build_buffer_summary_cards(self, summary: AnalysisSummary) -> list[ft.Control]:
        card_specs = [
            ("Buffertplatser", summary.buffer_included_count, ft.Colors.BLUE_700),
            (
                "Granngården",
                format_total_free(
                    summary.buffer_owner_counts.get(OWNER_GRANNGARDEN, 0),
                    summary.buffer_owner_free_counts.get(OWNER_GRANNGARDEN, 0),
                ),
                ft.Colors.TEAL_700,
            ),
            (
                "Mestergruppen",
                format_total_free(
                    summary.buffer_owner_counts.get(OWNER_MESTERGRUPPEN, 0),
                    summary.buffer_owner_free_counts.get(OWNER_MESTERGRUPPEN, 0),
                ),
                ft.Colors.ORANGE_700,
            ),
            ("Exkluderade", summary.buffer_excluded_count, ft.Colors.RED_700),
        ]
        return self._build_card_row(card_specs)

    def _sum_owner_free_counts(self, lookup: dict[tuple[str, str], int], owner_group: str) -> int:
        return sum(count for (group, _bucket_name), count in lookup.items() if group == owner_group)

    def _build_card_row(self, card_specs: list[tuple[str, int | str, str]]) -> list[ft.Control]:
        cards: list[ft.Control] = []
        xl_span = 12 / max(len(card_specs), 1)
        for title, value, color in card_specs:
            cards.append(
                ft.Container(
                    col={"sm": 6, "md": 4, "xl": xl_span},
                    padding=16,
                    border_radius=12,
                    bgcolor=ft.Colors.WHITE,
                    border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
                    content=ft.Column(
                        [
                            ft.Text(title, size=13, color=ft.Colors.BLUE_GREY_700),
                            ft.Text(str(value), size=28, weight=ft.FontWeight.BOLD, color=color),
                        ],
                        spacing=6,
                    ),
                )
            )
        return cards

    def _build_usage_day_table(self, rows: list, day_label: str) -> ft.Control:
        if not rows:
            return self._build_empty_state(f"Inga {day_label.lower()}-data hittades.")

        table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text(day_label)),
                ft.DataColumn(ft.Text("Rader")),
                ft.DataColumn(ft.Text("Plockat")),
                ft.DataColumn(ft.Text("Unika artiklar")),
                ft.DataColumn(ft.Text("Unika platser")),
                ft.DataColumn(ft.Text("Nya artiklar")),
                ft.DataColumn(ft.Text("Bort artiklar")),
                ft.DataColumn(ft.Text("Överlapp artiklar")),
                ft.DataColumn(ft.Text("Nya art+plats")),
                ft.DataColumn(ft.Text("Bort art+plats")),
                ft.DataColumn(ft.Text("Överlapp art+plats")),
            ],
            rows=[
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(row.day)),
                        ft.DataCell(ft.Text(str(row.row_count))),
                        ft.DataCell(ft.Text(self._format_quantity(row.total_picked_qty))),
                        ft.DataCell(ft.Text(str(row.unique_articles))),
                        ft.DataCell(ft.Text(str(row.unique_places))),
                        ft.DataCell(ft.Text(str(row.new_articles))),
                        ft.DataCell(ft.Text(str(row.dropped_articles))),
                        ft.DataCell(ft.Text(str(row.overlap_articles))),
                        ft.DataCell(ft.Text(str(row.new_article_place_pairs))),
                        ft.DataCell(ft.Text(str(row.dropped_article_place_pairs))),
                        ft.DataCell(ft.Text(str(row.overlap_article_place_pairs))),
                    ]
                )
                for row in rows
            ],
            column_spacing=18,
        )
        return self._wrap_table_card(
            f"{day_label} för dag",
            "Sortimentsbyte visas som skillnaden i unika artiklar mot föregående dag, med art+plats som sekundär signal.",
            table,
        )

    def _build_multi_place_article_table(self, summary: AnalysisSummary) -> ft.Control:
        if not summary.usage_multi_place_articles:
            return self._build_empty_state("Inga artiklar på flera plockplatser hittades.")

        table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("Artikelnummer")),
                ft.DataColumn(ft.Text("Artikelnamn")),
                ft.DataColumn(ft.Text("Plockplatser")),
                ft.DataColumn(ft.Text("Plockdagar")),
                ft.DataColumn(ft.Text("Plockat")),
                ft.DataColumn(ft.Text("Första dag")),
                ft.DataColumn(ft.Text("Sista dag")),
                ft.DataColumn(ft.Text("Platser")),
            ],
            rows=[
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(row.article_number)),
                        ft.DataCell(ft.Text(row.article_name)),
                        ft.DataCell(ft.Text(str(row.unique_places))),
                        ft.DataCell(ft.Text(str(row.unique_pick_days))),
                        ft.DataCell(ft.Text(self._format_quantity(row.total_picked_qty))),
                        ft.DataCell(ft.Text(row.first_pick_day)),
                        ft.DataCell(ft.Text(row.last_pick_day)),
                        ft.DataCell(ft.Text(row.places_preview)),
                    ]
                )
                for row in summary.usage_multi_place_articles
            ],
            column_spacing=18,
        )
        return self._wrap_table_card(
            "Artiklar på flera plockplatser",
            f"{summary.usage_multi_place_article_count} artiklar har plockats från fler än en plats i det laddade utdraget.",
            table,
        )

    def _build_usage_top_places_table(self, summary: AnalysisSummary) -> ft.Control:
        if not summary.usage_top_places:
            return self._build_empty_state("Inga matchade plockplatser hittades i pickloggen.")

        table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("Lagerplats")),
                ft.DataColumn(ft.Text("Ägare")),
                ft.DataColumn(ft.Text("Zon")),
                ft.DataColumn(ft.Text("Lagringsform")),
                ft.DataColumn(ft.Text("Rader")),
                ft.DataColumn(ft.Text("Unika artiklar")),
                ft.DataColumn(ft.Text("Plockat")),
                ft.DataColumn(ft.Text("Plockdagar")),
                ft.DataColumn(ft.Text("Första dag")),
                ft.DataColumn(ft.Text("Sista dag")),
            ],
            rows=[
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(row.lagerplats)),
                        ft.DataCell(ft.Text(row.owner_group)),
                        ft.DataCell(ft.Text(row.zone)),
                        ft.DataCell(ft.Text(row.storage_form)),
                        ft.DataCell(ft.Text(str(row.row_count))),
                        ft.DataCell(ft.Text(str(row.unique_articles))),
                        ft.DataCell(ft.Text(self._format_quantity(row.total_picked_qty))),
                        ft.DataCell(ft.Text(str(row.unique_pick_days))),
                        ft.DataCell(ft.Text(row.first_pick_day)),
                        ft.DataCell(ft.Text(row.last_pick_day)),
                    ]
                )
                for row in summary.usage_top_places
            ],
            column_spacing=18,
        )
        return self._wrap_table_card(
            "Mest använda plockplatser",
            "Visar matchade plockplatser med högst aktivitet i pickloggen.",
            table,
        )

    def _wrap_table_card(self, title: str, subtitle: str, table: ft.DataTable) -> ft.Control:
        return ft.Container(
            padding=16,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            border_radius=12,
            content=ft.Column(
                [
                    ft.Text(title, size=18, weight=ft.FontWeight.W_600),
                    ft.Text(subtitle, size=12, color=ft.Colors.BLUE_GREY_700),
                    ft.Row([table], scroll=ft.ScrollMode.ALWAYS),
                ],
                spacing=10,
            ),
        )

    def _build_empty_state(self, message: str) -> ft.Control:
        return ft.Container(
            padding=16,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            border_radius=12,
            content=ft.Text(message, color=ft.Colors.BLUE_GREY_700),
        )

    def _format_quantity(self, value: float) -> str:
        if float(value).is_integer():
            return str(int(value))
        return f"{value:.2f}".rstrip("0").rstrip(".")

    def _filter_usage_rows_by_interval(
        self,
        rows: list,
        start_day: str | None,
        end_day: str | None,
    ) -> list:
        return [
            row
            for row in rows
            if (not start_day or row.day >= start_day) and (not end_day or row.day <= end_day)
        ]

    def _get_usage_interval_rows(self, summary: AnalysisSummary, mode_key: str) -> list:
        if mode_key == USAGE_DAY_MODE_PICK:
            owner_rows = summary.usage_pick_day_owner_summaries
            all_rows = summary.usage_pick_day_summaries
        else:
            owner_rows = summary.usage_order_day_owner_summaries
            all_rows = summary.usage_order_day_summaries

        if self._usage_owner_filter == USAGE_OWNER_FILTER_ALL:
            return all_rows
        return owner_rows.get(self._usage_owner_filter, [])

    def _get_usage_visible_owner_groups(self, summary: AnalysisSummary) -> list[str]:
        visible_owner_groups = [
            owner_group
            for owner_group in summary.owner_groups
            if owner_group != OWNER_EXCLUDED
        ]
        if self._usage_owner_filter == USAGE_OWNER_FILTER_ALL:
            return visible_owner_groups
        return [owner_group for owner_group in visible_owner_groups if owner_group == self._usage_owner_filter]

    def _get_usage_total_places(self, summary: AnalysisSummary) -> int:
        if self._usage_owner_filter == USAGE_OWNER_FILTER_ALL:
            return summary.included_count
        return summary.owner_counts.get(self._usage_owner_filter, 0)

    def _build_usage_interval_card(
        self,
        *,
        mode_key: str,
        available_days: list[str],
        start_day: str | None,
        end_day: str | None,
        rows: list,
        selected_day: str | None,
        total_places: int,
    ) -> ft.Control:
        first_available = available_days[0] if available_days else "-"
        last_available = available_days[-1] if available_days else "-"

        return ft.Container(
            padding=16,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            border_radius=12,
            content=ft.Column(
                [
                    ft.Text("Datumintervall och trend", size=18, weight=ft.FontWeight.W_600),
                    ft.Text(
                        "Välj start och slut med kalendern. Klicka på en dag i grafen för att uppdatera matriserna nedanför.",
                        size=12,
                        color=ft.Colors.BLUE_GREY_700,
                    ),
                    ft.Text(
                        f"Tillgängligt spann: {first_available} - {last_available}",
                        size=12,
                        color=ft.Colors.BLUE_GREY_700,
                    ),
                    ft.Row(
                        [
                            ft.OutlinedButton(
                                f"Från: {start_day or '-'}",
                                icon=ft.Icons.CALENDAR_MONTH,
                                on_click=lambda _, mode_key=mode_key: self._open_usage_date_picker(mode_key, "start"),
                            ),
                            ft.OutlinedButton(
                                f"Till: {end_day or '-'}",
                                icon=ft.Icons.CALENDAR_MONTH,
                                on_click=lambda _, mode_key=mode_key: self._open_usage_date_picker(mode_key, "end"),
                            ),
                            ft.TextButton(
                                "Hela spannet",
                                icon=ft.Icons.RESTART_ALT,
                                on_click=lambda _, mode_key=mode_key: self._reset_usage_interval(mode_key),
                            ),
                            ft.FilledTonalButton(
                                "Avsluta jämförelse" if self.period_compare_mode else "Jämför perioder",
                                icon=ft.Icons.COMPARE_ARROWS,
                                on_click=lambda _, mode_key=mode_key: self._toggle_period_compare(mode_key),
                            ),
                        ],
                        wrap=True,
                        spacing=10,
                    ),
                    self._build_usage_interval_graph(
                        mode_key=mode_key,
                        rows=rows,
                        selected_day=selected_day,
                        total_places=total_places,
                    ),
                ],
                spacing=10,
            ),
        )

    def _build_usage_interval_graph(
        self,
        *,
        mode_key: str,
        rows: list,
        selected_day: str | None,
        total_places: int,
    ) -> ft.Control:
        if not rows:
            return self._build_empty_state("Inga dagar finns i det valda intervallet.")

        graph_height = 150
        day_columns: list[ft.Control] = []

        for row in rows:
            # Sortimentsomsättning: hur stor % av dagens artiklar var INTE med igår
            turnover_pct = (row.new_articles / max(row.unique_articles, 1) * 100.0) if row.unique_articles else 0.0
            # Platsbeläggning: hur stor % av plockplatserna användes
            usage_pct = (row.unique_places / max(total_places, 1) * 100.0) if total_places else 0.0

            turnover_height = int((turnover_pct / 100.0) * graph_height)
            usage_height = int((usage_pct / 100.0) * graph_height)
            tooltip = (
                f"{row.day}\n"
                f"Sortimentsomsättning: {row.new_articles} av {row.unique_articles} artiklar nya ({format_percent(turnover_pct)} %)\n"
                f"Platsbeläggning: {row.unique_places} av {total_places} platser ({format_percent(usage_pct)} %)"
            )

            if self.period_compare_mode:
                in_a = (self.period_a_start and self.period_a_end
                        and self.period_a_start <= row.day <= self.period_a_end)
                in_b = (self.period_b_start and self.period_b_end
                        and self.period_b_start <= row.day <= self.period_b_end)
                is_a_pending = self.period_click_count == 1 and row.day == self.period_a_start
                is_b_pending = self.period_click_count == 3 and row.day == self.period_b_start
                if in_a and in_b:
                    bar_border = ft.border.all(2, ft.Colors.PURPLE_400)
                    bar_bgcolor = ft.Colors.PURPLE_50
                elif in_a:
                    bar_border = ft.border.all(2, ft.Colors.BLUE_400)
                    bar_bgcolor = ft.Colors.BLUE_50
                elif in_b:
                    bar_border = ft.border.all(2, ft.Colors.ORANGE_400)
                    bar_bgcolor = ft.Colors.ORANGE_50
                elif is_a_pending:
                    bar_border = ft.border.all(2, ft.Colors.YELLOW_700)
                    bar_bgcolor = ft.Colors.YELLOW_50
                elif is_b_pending:
                    bar_border = ft.border.all(2, ft.Colors.ORANGE_300)
                    bar_bgcolor = ft.Colors.ORANGE_50
                else:
                    bar_border = ft.border.all(1, ft.Colors.BLUE_GREY_100)
                    bar_bgcolor = ft.Colors.BLUE_GREY_50
                on_tap_fn = lambda _, mk=mode_key, d=row.day: self._handle_period_click(mk, d)
            else:
                active = row.day == selected_day
                bar_border = ft.border.all(2 if active else 1, ft.Colors.BLUE_200 if active else ft.Colors.BLUE_GREY_100)
                bar_bgcolor = ft.Colors.BLUE_50 if active else ft.Colors.WHITE
                on_tap_fn = lambda _, mk=mode_key, d=row.day: self._set_usage_selected_day(mk, d)

            day_columns.append(
                ft.GestureDetector(
                    on_tap=on_tap_fn,
                    content=ft.Container(
                        width=64,
                        padding=8,
                        border_radius=12,
                        border=bar_border,
                        bgcolor=bar_bgcolor,
                        tooltip=tooltip,
                        content=ft.Column(
                            [
                                ft.Container(
                                    height=graph_height,
                                    alignment=ft.Alignment(0, 1),
                                    content=ft.Row(
                                        [
                                            ft.Container(
                                                width=14,
                                                height=max(turnover_height, 4),
                                                border_radius=4,
                                                bgcolor=ft.Colors.BLUE_400,
                                            ),
                                            ft.Container(
                                                width=14,
                                                height=max(usage_height, 4),
                                                border_radius=4,
                                                bgcolor=ft.Colors.TEAL_400,
                                            ),
                                        ],
                                        alignment=ft.MainAxisAlignment.CENTER,
                                        vertical_alignment=ft.CrossAxisAlignment.END,
                                        spacing=8,
                                    ),
                                ),
                                ft.Text(row.day[5:], size=11, color=ft.Colors.BLUE_GREY_700),
                                ft.Text(
                                    f"{format_percent(turnover_pct)} %",
                                    size=10,
                                    color=ft.Colors.BLUE_GREY_700,
                                ),
                            ],
                            spacing=6,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                    ),
                )
            )

        return ft.Column(
            [
                ft.Row(
                    [
                        self._build_graph_legend_chip(ft.Colors.BLUE_400, "Sortimentsomsättning %"),
                        self._build_graph_legend_chip(ft.Colors.TEAL_400, "Platsbeläggning %"),
                    ],
                    wrap=True,
                    spacing=12,
                ),
                ft.Text(
                    "Sortimentsomsättning = % av dagens artiklar som inte fanns med föregående dag. "
                    "Platsbeläggning = % av plockplatser som användes. Klicka på en dag för att välja den.",
                    size=12,
                    color=ft.Colors.BLUE_GREY_700,
                ),
                ft.Row(day_columns, scroll=ft.ScrollMode.ALWAYS, spacing=10),
            ],
            spacing=10,
        )

    def _build_graph_legend_chip(self, color: str, label: str) -> ft.Control:
        return ft.Row(
            [
                ft.Container(width=12, height=12, border_radius=6, bgcolor=color),
                ft.Text(label, size=12, color=ft.Colors.BLUE_GREY_700),
            ],
            spacing=6,
        )

    def _build_usage_daily_pivot_card(
        self,
        *,
        title: str,
        row_label: str,
        dimension: str,
        bucket_names: list[str],
        owner_groups: list[str],
        total_lookup: dict[tuple[str, str], int],
        used_lookup: dict[tuple[str, str, str], int],
        day_mode: str,
        day_value: str,
    ) -> ft.Control:
        visible_owner_groups, visible_bucket_names = build_matrix_data(
            owner_groups,
            bucket_names,
            total_lookup,
        )

        table_columns = [ft.DataColumn(ft.Text(row_label))] + [
            ft.DataColumn(ft.Text(owner_group)) for owner_group in visible_owner_groups
        ]

        rows = []
        for bucket_name in visible_bucket_names:
            cells = [ft.DataCell(ft.Text(bucket_name))]
            for owner_group in visible_owner_groups:
                total_count = total_lookup.get((owner_group, bucket_name), 0)
                used_count = used_lookup.get((day_value, owner_group, bucket_name), 0)
                cells.append(
                    ft.DataCell(
                        self._build_usage_daily_drilldown_cell(
                            value=format_used_total(used_count, total_count),
                            owner_group=owner_group,
                            dimension=dimension,
                            bucket_name=bucket_name,
                            day_mode=day_mode,
                            day_value=day_value,
                        )
                    )
                )
            rows.append(ft.DataRow(cells=cells))

        return ft.Container(
            padding=16,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            border_radius=12,
            content=ft.Column(
                [
                    ft.Text(title, size=18, weight=ft.FontWeight.W_600),
                    ft.Text(
                        "Värde = använda plockplatser / totalt antal plockplatser.",
                        size=12,
                        color=ft.Colors.BLUE_GREY_700,
                    ),
                    ft.Text(
                        "Dubbelklick eller håll inne på ett värde för drilldown med icke använda platser.",
                        size=12,
                        color=ft.Colors.BLUE_GREY_700,
                    ),
                    ft.Row(
                        [ft.DataTable(columns=table_columns, rows=rows, column_spacing=18)],
                        scroll=ft.ScrollMode.ALWAYS,
                    ),
                ],
                spacing=10,
            ),
        )

    def _build_pivot_card(
        self,
        *,
        title: str,
        row_label: str,
        dimension: str,
        bucket_names: list[str],
        total_lookup: dict[tuple[str, str], int],
        free_lookup: dict[tuple[str, str], int],
        zero_lookup: dict[tuple[str, str], int],
    ) -> ft.Control:
        visible_owner_groups, visible_bucket_names = build_matrix_data(
            self.summary.owner_groups if self.summary else [],
            bucket_names,
            total_lookup,
        )

        table_columns = [ft.DataColumn(ft.Text(row_label))] + [
            ft.DataColumn(ft.Text(owner_group)) for owner_group in visible_owner_groups
        ]

        rows = []
        for bucket_name in visible_bucket_names:
            cells = [ft.DataCell(ft.Text(bucket_name))]
            for owner_group in visible_owner_groups:
                total_count = total_lookup.get((owner_group, bucket_name), 0)
                free_count = free_lookup.get((owner_group, bucket_name), 0)
                zero_count = zero_lookup.get((owner_group, bucket_name), 0)
                cells.append(
                    ft.DataCell(
                        self._build_drilldown_cell(
                            value=format_capacity_triplet(total_count, free_count, zero_count),
                            owner_group=owner_group,
                            dimension=dimension,
                            bucket_name=bucket_name,
                        )
                    )
                )
            rows.append(ft.DataRow(cells=cells))

        return ft.Container(
            padding=16,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            border_radius=12,
            content=ft.Column(
                [
                    ft.Text(title, size=18, weight=ft.FontWeight.W_600),
                    ft.Text(
                        "Värde = lediga / lediga+0 plocksaldo / totalt antal platser.",
                        size=12,
                        color=ft.Colors.BLUE_GREY_700,
                    ),
                    ft.Text(
                        "Dubbelklick eller håll inne på ett värde för drilldown.",
                        size=12,
                        color=ft.Colors.BLUE_GREY_700,
                    ),
                    ft.Row(
                        [ft.DataTable(columns=table_columns, rows=rows, column_spacing=18)],
                        scroll=ft.ScrollMode.ALWAYS,
                    ),
                ],
                spacing=10,
            ),
        )

    def _build_usage_daily_drilldown_cell(
        self,
        *,
        value: str,
        owner_group: str,
        dimension: str,
        bucket_name: str,
        day_mode: str,
        day_value: str,
    ) -> ft.Control:
        return ft.GestureDetector(
            on_double_tap=lambda _, owner_group=owner_group, dimension=dimension, bucket_name=bucket_name, day_mode=day_mode, day_value=day_value: self._open_usage_day_drilldown_tab(
                owner_group,
                dimension,
                bucket_name,
                day_mode,
                day_value,
            ),
            on_long_press=lambda _, owner_group=owner_group, dimension=dimension, bucket_name=bucket_name, day_mode=day_mode, day_value=day_value: self._open_usage_day_drilldown_tab(
                owner_group,
                dimension,
                bucket_name,
                day_mode,
                day_value,
            ),
            content=ft.Container(
                padding=ft.padding.symmetric(vertical=6, horizontal=2),
                content=ft.Text(value, tooltip="Dubbelklick för icke använda platser"),
            ),
        )

    def _build_drilldown_cell(
        self,
        *,
        value: str,
        owner_group: str,
        dimension: str,
        bucket_name: str,
    ) -> ft.Control:
        return ft.GestureDetector(
            on_double_tap=lambda _, owner_group=owner_group, dimension=dimension, bucket_name=bucket_name: self._show_drilldown_menu(
                owner_group, dimension, bucket_name
            ),
            on_long_press=lambda _, owner_group=owner_group, dimension=dimension, bucket_name=bucket_name: self._show_drilldown_menu(
                owner_group, dimension, bucket_name
            ),
            content=ft.Container(
                padding=ft.padding.symmetric(vertical=6, horizontal=2),
                content=ft.Text(value, tooltip="Dubbelklick för drilldown"),
            ),
        )

    def _show_drilldown_menu(self, owner_group: str, dimension: str, bucket_name: str) -> None:
        if not self.summary:
            return

        command_buttons = []
        for status, label, icon in DRILLDOWN_COMMANDS:
            command_buttons.append(
                ft.FilledTonalButton(
                    label,
                    icon=icon,
                    on_click=lambda _, status=status: self._open_drilldown_from_dialog(
                        owner_group,
                        dimension,
                        bucket_name,
                        status,
                    ),
                )
            )

        dialog = ft.AlertDialog(
            modal=False,
            title=ft.Text(self._format_context_title(owner_group, dimension, bucket_name)),
            content=ft.Column(command_buttons, tight=True, spacing=8),
            actions=[ft.TextButton("Stäng", on_click=self._close_dialog)],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self.page.dialog = dialog
        dialog.open = True
        self.page.update()

    def _open_drilldown_from_dialog(
        self,
        owner_group: str,
        dimension: str,
        bucket_name: str,
        status: str,
    ) -> None:
        self._close_dialog()
        self._open_drilldown_tab(owner_group, dimension, bucket_name, status)

    def _close_dialog(self, _: ft.ControlEvent | None = None) -> None:
        if self.page.dialog:
            self.page.dialog.open = False
            self.page.update()

    def _open_drilldown_tab(
        self,
        owner_group: str,
        dimension: str,
        bucket_name: str,
        status: str,
    ) -> None:
        tab_id = f"drilldown-{next(self._drilldown_counter)}"
        tab_state = DrilldownTabState(
            tab_id=tab_id,
            title=self._format_tab_title(owner_group, dimension, bucket_name, status),
            owner_group=owner_group,
            dimension=dimension,
            bucket_name=bucket_name,
            status=status,
        )
        self.drilldown_tabs.append(tab_state)
        self.active_drilldown_tab_id = tab_id
        self._refresh_drilldown_section()
        self.page.update()

    def _open_usage_day_drilldown_tab(
        self,
        owner_group: str,
        dimension: str,
        bucket_name: str,
        day_mode: str,
        day_value: str,
    ) -> None:
        tab_id = f"drilldown-{next(self._drilldown_counter)}"
        day_label = "Plockdag" if day_mode == USAGE_DAY_MODE_PICK else "Orderdag"
        tab_state = DrilldownTabState(
            tab_id=tab_id,
            title=f"{day_label} {day_value} • {owner_group} • {bucket_name} • Icke använda",
            owner_group=owner_group,
            dimension=dimension,
            bucket_name=bucket_name,
            status=STATUS_UNUSED_DAY,
            source="usage_day",
            day_mode=day_mode,
            day_value=day_value,
        )
        self.drilldown_tabs.append(tab_state)
        self.active_drilldown_tab_id = tab_id
        self._refresh_drilldown_section()
        self.page.update()

    def _refresh_drilldown_section(self) -> None:
        if not self.drilldown_tabs or not self.summary:
            self.drilldown_section.visible = False
            self.drilldown_tab_bar.controls = []
            self.drilldown_content.content = None
            return

        active_tab = self._get_active_drilldown_tab()
        if not active_tab:
            return

        self.drilldown_section.visible = True
        self.drilldown_tab_bar.controls = [
            self._build_drilldown_tab_chip(tab_state, active=tab_state.tab_id == active_tab.tab_id)
            for tab_state in self.drilldown_tabs
        ]

        if active_tab.source == "usage_day":
            rows = get_usage_day_drilldown_rows(
                self.summary,
                owner_group=active_tab.owner_group,
                dimension=active_tab.dimension,
                bucket_name=active_tab.bucket_name,
                day_mode=active_tab.day_mode or USAGE_DAY_MODE_PICK,
                day_value=active_tab.day_value or "",
                search_text=active_tab.search_text,
            )
        else:
            rows = get_drilldown_rows(
                self.summary,
                owner_group=active_tab.owner_group,
                dimension=active_tab.dimension,
                bucket_name=active_tab.bucket_name,
                status=active_tab.status,
                search_text=active_tab.search_text,
            )

        self.drilldown_content.content = ft.Column(
            [
                ft.Text(active_tab.title, size=16, weight=ft.FontWeight.W_600),
                ft.Row(
                    [
                        ft.TextField(
                            label="Sök lagerplats",
                            value=active_tab.search_text,
                            width=320,
                            on_change=lambda e, tab_id=active_tab.tab_id: self._update_drilldown_search(
                                tab_id,
                                e.control.value,
                            ),
                        ),
                        ft.FilledButton(
                            "Exportera urval",
                            icon=ft.Icons.DOWNLOAD,
                            on_click=lambda _, tab_id=active_tab.tab_id: self._export_drilldown(tab_id),
                        ),
                        ft.Text(
                            f"{len(rows)} platser",
                            size=12,
                            color=ft.Colors.BLUE_GREY_700,
                        ),
                    ],
                    wrap=True,
                    spacing=10,
                ),
                self._build_drilldown_table(rows),
            ],
            spacing=12,
        )

    def _build_drilldown_tab_chip(self, tab_state: DrilldownTabState, *, active: bool) -> ft.Control:
        tab_button: ft.Control
        if active:
            tab_button = ft.FilledTonalButton(
                tab_state.title,
                on_click=lambda _, tab_id=tab_state.tab_id: self._activate_drilldown_tab(tab_id),
            )
        else:
            tab_button = ft.TextButton(
                tab_state.title,
                on_click=lambda _, tab_id=tab_state.tab_id: self._activate_drilldown_tab(tab_id),
            )

        return ft.Container(
            padding=ft.padding.only(right=4),
            content=ft.Row(
                [
                    tab_button,
                    ft.IconButton(
                        ft.Icons.CLOSE,
                        icon_size=16,
                        tooltip="Stäng flik",
                        on_click=lambda _, tab_id=tab_state.tab_id: self._close_drilldown_tab(tab_id),
                    ),
                ],
                spacing=0,
                tight=True,
            ),
        )

    def _build_drilldown_table(self, rows: list[DrilldownRow]) -> ft.Control:
        if not rows:
            return ft.Container(
                padding=16,
                border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
                border_radius=12,
                content=ft.Text("Inga platser matchar urvalet.", color=ft.Colors.BLUE_GREY_700),
            )

        table = ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("Lagerplats")),
                ft.DataColumn(ft.Text("Ägare")),
                ft.DataColumn(ft.Text("Zon")),
                ft.DataColumn(ft.Text("Lagringsform")),
                ft.DataColumn(ft.Text("Status")),
            ],
            rows=[
                ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(row.lagerplats)),
                        ft.DataCell(ft.Text(row.owner_group)),
                        ft.DataCell(ft.Text(row.zone)),
                        ft.DataCell(ft.Text(row.storage_form)),
                        ft.DataCell(ft.Text(DRILLDOWN_STATUS_LABELS.get(row.status, row.status))),
                    ]
                )
                for row in rows
            ],
            column_spacing=18,
        )

        return ft.Container(
            padding=12,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            border_radius=12,
            content=ft.Row([table], scroll=ft.ScrollMode.ALWAYS),
        )

    def _update_drilldown_search(self, tab_id: str, search_text: str) -> None:
        tab_state = self._get_tab_by_id(tab_id)
        if not tab_state:
            return
        tab_state.search_text = search_text
        self._refresh_drilldown_section()
        self.page.update()

    def _activate_drilldown_tab(self, tab_id: str) -> None:
        self.active_drilldown_tab_id = tab_id
        self._refresh_drilldown_section()
        self.page.update()

    def _close_drilldown_tab(self, tab_id: str) -> None:
        self.drilldown_tabs = [tab for tab in self.drilldown_tabs if tab.tab_id != tab_id]
        if self.active_drilldown_tab_id == tab_id:
            self.active_drilldown_tab_id = self.drilldown_tabs[-1].tab_id if self.drilldown_tabs else None
        self._refresh_drilldown_section()
        self.page.update()

    def _get_active_drilldown_tab(self) -> DrilldownTabState | None:
        if not self.drilldown_tabs:
            return None
        if self.active_drilldown_tab_id is None:
            self.active_drilldown_tab_id = self.drilldown_tabs[0].tab_id
        return self._get_tab_by_id(self.active_drilldown_tab_id)

    def _get_tab_by_id(self, tab_id: str | None) -> DrilldownTabState | None:
        if tab_id is None:
            return None
        for tab_state in self.drilldown_tabs:
            if tab_state.tab_id == tab_id:
                return tab_state
        return None

    def _export_drilldown(self, tab_id: str) -> None:
        if not self.summary:
            self._show_message("Ladda en fil innan export.")
            return
        tab_state = self._get_tab_by_id(tab_id)
        if not tab_state:
            self._show_message("Kunde inte hitta drilldown-fliken.")
            return

        if tab_state.source == "usage_day":
            rows = get_usage_day_drilldown_rows(
                self.summary,
                owner_group=tab_state.owner_group,
                dimension=tab_state.dimension,
                bucket_name=tab_state.bucket_name,
                day_mode=tab_state.day_mode or USAGE_DAY_MODE_PICK,
                day_value=tab_state.day_value or "",
                search_text=tab_state.search_text,
            )
        else:
            rows = get_drilldown_rows(
                self.summary,
                owner_group=tab_state.owner_group,
                dimension=tab_state.dimension,
                bucket_name=tab_state.bucket_name,
                status=tab_state.status,
                search_text=tab_state.search_text,
            )
        export_path = export_drilldown_rows(
            self.summary,
            rows,
            EXPORT_DIR,
            owner_group=tab_state.owner_group,
            dimension=tab_state.dimension,
            bucket_name=tab_state.bucket_name,
            status_label=DRILLDOWN_STATUS_LABELS.get(tab_state.status, tab_state.status),
        )
        self._show_message(f"Drilldown sparad till {export_path}")

    def _format_context_title(self, owner_group: str, dimension: str, bucket_name: str) -> str:
        return f"{owner_group} / {self._dimension_label(dimension)} / {bucket_name}"

    def _format_tab_title(self, owner_group: str, dimension: str, bucket_name: str, status: str) -> str:
        return f"{owner_group} • {bucket_name} • {DRILLDOWN_STATUS_LABELS.get(status, status)}"

    def _dimension_label(self, dimension: str) -> str:
        if dimension == DIMENSION_ZONE:
            return "Zon"
        if dimension == DIMENSION_STORAGE:
            return "Lagringsform"
        return dimension

    # ── Problemläge ───────────────────────────────────────────────────────────

    def _build_problemlage_section(self) -> ft.Control:
        eff = self.efficiency
        bolag = self.active_bolag
        owner = OWNER_GRANNGARDEN if bolag == BOLAG_GG else OWNER_MESTERGRUPPEN

        if not eff:
            return ft.Column(
                [
                    ft.Text("Problemläge – Onödiga sortimentsbyten", size=20, weight=ft.FontWeight.W_600),
                    self._build_empty_state("Ingen pick_location_log hittades. Ladda upp v_ask_pick_location_log-*.csv för att se analys."),
                ],
                spacing=12,
            )

        if eff.error:
            return ft.Column(
                [
                    ft.Text("Problemläge – Onödiga sortimentsbyten", size=20, weight=ft.FontWeight.W_600),
                    self._build_empty_state(f"Fel vid analys: {eff.error}"),
                ],
                spacing=12,
            )

        # Filtrera på aktiv ägare
        bolag_stats = [s for s in eff.swap_stats if s.owner == owner]
        bolag_waits = [w for w in eff.wait_distributions if w.owner == owner]

        total_out = sum(s.total_out for s in bolag_stats)
        total_forced = sum(s.forced_count for s in bolag_stats)
        total_active = sum(s.active_count for s in bolag_stats)
        total_forced_return = sum(s.forced_return_3d for s in bolag_stats)
        total_picked_next_day = sum(s.evicted_picked_next_day for s in bolag_stats)

        forced_pct = 100 * total_forced / (total_forced + total_active) if (total_forced + total_active) else 0.0
        return_pct = 100 * total_forced_return / total_forced if total_forced else 0.0
        picked_next_day_pct = 100 * total_picked_next_day / total_out if total_out else 0.0

        summary_cards = ft.ResponsiveRow(
            [
                self._build_stat_card("Totalt ut-rörelser", total_out, ft.Colors.BLUE_700),
                self._build_stat_card("Kapacitetstvång", f"{total_forced} ({format_percent(forced_pct)} %)", ft.Colors.ORANGE_700),
                self._build_stat_card("Aktivt val", str(total_active), ft.Colors.TEAL_700),
                self._build_stat_card("Kom tillbaka ≤3 dagar", f"{total_forced_return} ({format_percent(return_pct)} %)", ft.Colors.RED_700),
                self._build_stat_card("Plockades inom 2 dagar", f"{total_picked_next_day} ({format_percent(picked_next_day_pct)} %)", ft.Colors.DEEP_PURPLE_700),
            ],
            run_spacing=12,
            spacing=12,
        )

        # Moves per dag – graf
        moves_chart = self._build_moves_per_day_chart(eff.moves_per_day)

        # Zon-kort (ersätter swap-tabell)
        zone_cards = self._build_swap_zone_cards(bolag_stats)

        # Kompakt väntetidssammanfattning (ersätter väntetidstabell)
        wait_summary = self._build_wait_summary(bolag_waits)

        return ft.Column(
            [
                ft.Text("Problemläge – Onödiga sortimentsbyten", size=20, weight=ft.FontWeight.W_600),
                ft.Text(
                    "Kapacitetstvång = ny artikel inom 24h. "
                    "Aktivt val = plats tom >24h. Återkomst = utbytt artikel tillbaka ≤3 dagar.",
                    size=12,
                    color=ft.Colors.BLUE_GREY_700,
                ),
                ft.Text(
                    f"Källa: {eff.source_file.name} | Genererad: {eff.generated_at.strftime('%Y-%m-%d %H:%M')}",
                    size=12,
                    color=ft.Colors.BLUE_GREY_700,
                ),
                summary_cards,
                zone_cards,
                moves_chart,
                wait_summary,
            ],
            spacing=16,
        )

    def _build_stat_card(self, title: str, value: int | str, color: str) -> ft.Control:
        return ft.Container(
            col={"sm": 6, "md": 3},
            padding=16,
            border_radius=12,
            bgcolor=ft.Colors.WHITE,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            content=ft.Column(
                [
                    ft.Text(title, size=13, color=ft.Colors.BLUE_GREY_700),
                    ft.Text(str(value), size=24, weight=ft.FontWeight.BOLD, color=color),
                ],
                spacing=6,
            ),
        )

    def _build_moves_per_day_chart(self, moves_per_day: dict[str, int]) -> ft.Control:
        if not moves_per_day:
            return self._build_empty_state("Inga dagliga rörelser att visa.")

        sorted_days = sorted(moves_per_day.items())
        max_moves = max(v for _, v in sorted_days) or 1
        graph_height = 120

        day_cols = []
        for day, count in sorted_days:
            bar_height = int((count / max_moves) * graph_height)
            day_cols.append(
                ft.Container(
                    width=52,
                    padding=ft.padding.symmetric(horizontal=4),
                    content=ft.Column(
                        [
                            ft.Container(
                                height=graph_height,
                                alignment=ft.Alignment(0, 1),
                                content=ft.Container(
                                    width=28,
                                    height=max(bar_height, 3),
                                    border_radius=4,
                                    bgcolor=ft.Colors.BLUE_400,
                                    tooltip=f"{day}: {count} ut-rörelser",
                                ),
                            ),
                            ft.Text(day[5:], size=10, color=ft.Colors.BLUE_GREY_700),
                            ft.Text(str(count), size=10, color=ft.Colors.BLUE_GREY_700),
                        ],
                        spacing=4,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                )
            )

        return ft.Container(
            padding=16,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            border_radius=12,
            content=ft.Column(
                [
                    ft.Text("Ut-rörelser per dag", size=16, weight=ft.FontWeight.W_600),
                    ft.Text("Antal gånger en artikel lämnade en plockplats per dag.", size=12, color=ft.Colors.BLUE_GREY_700),
                    ft.Row(day_cols, scroll=ft.ScrollMode.ALWAYS, spacing=4),
                ],
                spacing=10,
            ),
        )

    def _build_swap_zone_cards(self, stats) -> ft.Control:
        if not stats:
            return self._build_empty_state("Ingen bytesstatistik för valt bolag.")

        cards = []
        for s in sorted(stats, key=lambda x: x.zone):
            forced_color = (
                ft.Colors.RED_700 if s.forced_pct > 80
                else ft.Colors.ORANGE_700 if s.forced_pct > 60
                else ft.Colors.GREEN_700
            )
            cards.append(ft.Container(
                col={"sm": 6, "md": 3},
                padding=14,
                border_radius=12,
                bgcolor=ft.Colors.WHITE,
                border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
                content=ft.Column(
                    [
                        ft.Text(f"Zon {s.zone}", size=13, weight=ft.FontWeight.W_600),
                        ft.Text(
                            f"{format_percent(s.forced_pct)} % tvångsbyte",
                            size=22,
                            weight=ft.FontWeight.BOLD,
                            color=forced_color,
                        ),
                        ft.Text(
                            f"{format_percent(s.forced_return_pct)} % tillbaka ≤3d",
                            size=12,
                            color=ft.Colors.BLUE_GREY_700,
                        ),
                        ft.Text(
                            f"{s.total_out} ut-rörelser totalt",
                            size=12,
                            color=ft.Colors.BLUE_GREY_600,
                        ),
                    ],
                    spacing=4,
                ),
            ))
        return ft.ResponsiveRow(cards, run_spacing=10, spacing=10)

    def _build_wait_summary(self, wait_distributions) -> ft.Control:
        if not wait_distributions:
            return self._build_empty_state("Ingen väntetidsdata för valt bolag.")

        bin_order = ["0–1h", "1–4h", "4–24h", "1–3 dagar", "3–7 dagar", "7+ dagar"]
        totals: dict[str, int] = {b: 0 for b in bin_order}
        for wd in wait_distributions:
            for b in bin_order:
                totals[b] += wd.bins.get(b, 0)
        total = sum(totals.values()) or 1

        chips = []
        for label in bin_order:
            is_reactive = label in ("0–1h", "1–4h", "4–24h")
            pct = 100 * totals[label] / total
            chips.append(ft.Container(
                padding=ft.padding.symmetric(vertical=8, horizontal=12),
                border_radius=8,
                bgcolor=ft.Colors.RED_50 if is_reactive else ft.Colors.BLUE_GREY_50,
                border=ft.border.all(1, ft.Colors.RED_200 if is_reactive else ft.Colors.BLUE_GREY_100),
                content=ft.Column(
                    [
                        ft.Text(label, size=11, color=ft.Colors.BLUE_GREY_700),
                        ft.Text(
                            f"{format_percent(pct)} %",
                            size=18,
                            weight=ft.FontWeight.BOLD,
                            color=ft.Colors.RED_700 if is_reactive else ft.Colors.BLUE_GREY_800,
                        ),
                        ft.Text(str(totals[label]), size=11, color=ft.Colors.BLUE_GREY_600),
                    ],
                    spacing=2,
                ),
            ))

        return ft.Container(
            padding=14,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            border_radius=12,
            bgcolor=ft.Colors.WHITE,
            content=ft.Column(
                [
                    ft.Text("Väntetid till nästa artikel", size=14, weight=ft.FontWeight.W_600),
                    ft.Text(
                        "Hur länge platsen stod tom innan nästa artikel. Röd = ≤24h (tvångsbyte).",
                        size=12,
                        color=ft.Colors.BLUE_GREY_700,
                    ),
                    ft.Row(chips, wrap=True, spacing=8, run_spacing=8),
                ],
                spacing=10,
            ),
        )

    # ── Sortimentsstyrning ────────────────────────────────────────────────────

    def _build_sortimentsstyrning_section(self) -> ft.Control:
        eff = self.efficiency
        bolag = self.active_bolag
        owner = OWNER_GRANNGARDEN if bolag == BOLAG_GG else OWNER_MESTERGRUPPEN

        if not eff:
            return ft.Column(
                [
                    ft.Text("Sortimentsstyrning", size=20, weight=ft.FontWeight.W_600),
                    self._build_empty_state("Ingen pick_location_log hittades."),
                ],
                spacing=12,
            )

        if eff.error:
            return ft.Column(
                [
                    ft.Text("Sortimentsstyrning", size=20, weight=ft.FontWeight.W_600),
                    self._build_empty_state(f"Fel vid analys: {eff.error}"),
                ],
                spacing=12,
            )

        # Filtrera artiklar på bolag
        cats = [a for a in eff.article_categories if a.owner == owner]

        # Kategorisummary
        cat_counts: dict[str, int] = {c: 0 for c in CATEGORY_ORDER}
        for a in cats:
            cat_counts[a.category] = cat_counts.get(a.category, 0) + 1

        cat_cards = ft.ResponsiveRow(
            [
                ft.Container(
                    col={"sm": 6, "md": 4, "lg": 2},
                    padding=12,
                    border_radius=12,
                    bgcolor=ft.Colors.WHITE,
                    border=ft.border.all(2, CATEGORY_COLORS.get(cat, "#9e9e9e")),
                    content=ft.Column(
                        [
                            ft.Text(cat, size=12, color=ft.Colors.BLUE_GREY_700),
                            ft.Text(
                                str(cat_counts.get(cat, 0)),
                                size=26,
                                weight=ft.FontWeight.BOLD,
                                color=CATEGORY_COLORS.get(cat, "#424242"),
                            ),
                        ],
                        spacing=4,
                    ),
                )
                for cat in CATEGORY_ORDER
            ],
            run_spacing=10,
            spacing=10,
        )

        # Tröskelinfo
        threshold_info = ft.Container(
            padding=12,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            border_radius=12,
            bgcolor=ft.Colors.BLUE_GREY_50,
            content=ft.Column(
                [
                    ft.Text("Tröskelvärden (ej sparade)", size=14, weight=ft.FontWeight.W_600),
                    ft.Text(
                        f"Stanna alltid: ≥ {self.eff_threshold_stanna:.0f}% av dagar i tvådagarssortiment",
                        size=13,
                        color=CATEGORY_COLORS[CATEGORY_STANNA],
                    ),
                    ft.Text(
                        f"Mellanzon: {self.eff_threshold_lamna:.0f}–{self.eff_threshold_stanna:.0f}%",
                        size=13,
                        color=CATEGORY_COLORS[CATEGORY_MELLAN],
                    ),
                    ft.Text(
                        f"Kan lämna: < {self.eff_threshold_lamna:.0f}% OCH har buffert",
                        size=13,
                        color=CATEGORY_COLORS[CATEGORY_LAMNA],
                    ),
                    ft.Text(
                        f"Kritisk: < {self.eff_threshold_lamna:.0f}% OCH ingen buffert",
                        size=13,
                        color=CATEGORY_COLORS[CATEGORY_KRITISK],
                    ),
                    ft.Text(
                        "Aldrig plockad: 0 plock i perioden",
                        size=13,
                        color=CATEGORY_COLORS[CATEGORY_ALDRIG],
                    ),
                    ft.Text(
                        f"Tvådagsfrekvens bygger på {eff.total_days_in_log} dagar i pickloggen.",
                        size=12,
                        color=ft.Colors.BLUE_GREY_700,
                    ),
                ],
                spacing=6,
            ),
        )

        export_btn = ft.OutlinedButton(
            "Exportera artikellista",
            icon=ft.Icons.DOWNLOAD,
            on_click=self._export_sortiment,
        )

        return ft.Column(
            [
                ft.Text("Sortimentsstyrning", size=20, weight=ft.FontWeight.W_600),
                ft.Text(
                    "Artiklar klassificeras baserat på hur ofta de behövs i tvådagarssortimentet. "
                    "Tvådagarssortiment = plockas för avgångsdag eller dagen före.",
                    size=12,
                    color=ft.Colors.BLUE_GREY_700,
                ),
                threshold_info,
                cat_cards,
                export_btn,
            ],
            spacing=16,
        )

    def _export_sortiment(self, _) -> None:
        if not self.efficiency:
            self._show_message("Ingen data att exportera.")
            return
        try:
            if self.active_bolag == BOLAG_BADA:
                cats = self.efficiency.article_categories
                label = "alla"
            else:
                owner = OWNER_GRANNGARDEN if self.active_bolag == BOLAG_GG else OWNER_MESTERGRUPPEN
                cats = [a for a in self.efficiency.article_categories if a.owner == owner]
                label = owner
            path = export_efficiency_sortiment(cats, label, EXPORT_DIR)
            self._show_message(f"Exporterad: {path.name}")
        except Exception as exc:
            self._show_message(f"Export misslyckades: {exc}")

    # ── Daglig styrning ───────────────────────────────────────────────────────

    def _build_dagligstyring_section(self) -> ft.Control:
        eff = self.efficiency
        bolag = self.active_bolag
        owner = OWNER_GRANNGARDEN if bolag == BOLAG_GG else OWNER_MESTERGRUPPEN

        if not eff:
            return ft.Column(
                [
                    ft.Text("Daglig styrning – Rekommendationer idag", size=20, weight=ft.FontWeight.W_600),
                    self._build_empty_state("Ingen pick_location_log hittades."),
                ],
                spacing=12,
            )

        if eff.error:
            return ft.Column(
                [
                    ft.Text("Daglig styrning – Rekommendationer idag", size=20, weight=ft.FontWeight.W_600),
                    self._build_empty_state(f"Fel vid analys: {eff.error}"),
                ],
                spacing=12,
            )

        move_out = [a for a in eff.recommendations_move_out if a.owner == owner]
        missing = [m for m in eff.recommendations_missing if m.get("bolag") == bolag]

        # Kapacitetsinfo
        cap_stats = [c for c in eff.capacity_stats if c.owner == owner]
        capacity_cards = ft.ResponsiveRow(
            [
                ft.Container(
                    col={"sm": 6, "md": 3},
                    padding=12,
                    border_radius=12,
                    bgcolor=ft.Colors.WHITE,
                    border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
                    content=ft.Column(
                        [
                            ft.Text(f"Zon {c.zone}", size=12, weight=ft.FontWeight.W_600),
                            ft.Text(f"Totalt: {c.total}", size=12, color=ft.Colors.BLUE_GREY_700),
                            ft.Text(f"Vanlig: {c.vanlig_belagda}/{c.vanlig_total} belagda", size=12, color=ft.Colors.BLUE_GREY_700),
                            ft.Text(f"Hyll: {c.hyll_belagda}/{c.hyll_total} belagda", size=12, color=ft.Colors.BLUE_GREY_700),
                            ft.Text(
                                f"Beläggning: {format_percent(c.belaggning_pct)} %",
                                size=13,
                                weight=ft.FontWeight.W_600,
                                color=ft.Colors.ORANGE_700 if c.belaggning_pct > 90 else ft.Colors.GREEN_700,
                            ),
                        ],
                        spacing=4,
                    ),
                )
                for c in sorted(cap_stats, key=lambda x: x.zone)
            ],
            run_spacing=10,
            spacing=10,
        )

        move_out_card = ft.Container(
            padding=16,
            border_radius=12,
            bgcolor=ft.Colors.WHITE,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            content=ft.Row(
                [
                    ft.Column(
                        [
                            ft.Text("Flytta ut från plockplats", size=14, weight=ft.FontWeight.W_600),
                            ft.Text(
                                f"{len(move_out)} artiklar",
                                size=28,
                                weight=ft.FontWeight.BOLD,
                                color=ft.Colors.BLUE_700,
                            ),
                            ft.Text(
                                "Kan lämna eller Aldrig plockad – har buffert.",
                                size=12,
                                color=ft.Colors.BLUE_GREY_700,
                            ),
                        ],
                        spacing=4,
                        expand=True,
                    ),
                    ft.OutlinedButton(
                        "Exportera lista",
                        icon=ft.Icons.DOWNLOAD,
                        on_click=self._export_move_out,
                        disabled=len(move_out) == 0,
                    ),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        missing_card = ft.Container(
            padding=16,
            border_radius=12,
            bgcolor=ft.Colors.WHITE,
            border=ft.border.all(1, ft.Colors.ORANGE_100),
            content=ft.Row(
                [
                    ft.Column(
                        [
                            ft.Text("Saknar plockplats – har kundorder", size=14, weight=ft.FontWeight.W_600),
                            ft.Text(
                                f"{len(missing)} artiklar",
                                size=28,
                                weight=ft.FontWeight.BOLD,
                                color=ft.Colors.ORANGE_700 if missing else ft.Colors.GREEN_700,
                            ),
                            ft.Text(
                                "Öppen kundorder men ingen plockplats satt.",
                                size=12,
                                color=ft.Colors.BLUE_GREY_700,
                            ),
                        ],
                        spacing=4,
                        expand=True,
                    ),
                    ft.OutlinedButton(
                        "Exportera lista",
                        icon=ft.Icons.DOWNLOAD,
                        on_click=self._export_missing,
                        disabled=len(missing) == 0,
                    ),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

        return ft.Column(
            [
                ft.Text("Daglig styrning – Rekommendationer idag", size=20, weight=ft.FontWeight.W_600),
                ft.Text(
                    "Baserat på item_summary och sortimentskategorisering.",
                    size=12,
                    color=ft.Colors.BLUE_GREY_700,
                ),
                ft.Text("Kapacitet per zon", size=16, weight=ft.FontWeight.W_600),
                capacity_cards,
                move_out_card,
                missing_card,
            ],
            spacing=16,
        )

    # ── Periodjämförelse ──────────────────────────────────────────────────────

    def _toggle_period_compare(self, mode_key: str) -> None:
        self.period_compare_mode = not self.period_compare_mode
        if not self.period_compare_mode:
            self._reset_period_state()
        self.usage_section.content = self._build_usage_section()
        self.page.update()

    def _reset_period_state(self) -> None:
        self.period_click_count = 0
        self.period_a_start = None
        self.period_a_end = None
        self.period_b_start = None
        self.period_b_end = None

    def _handle_period_click(self, mode_key: str, day: str) -> None:
        if self.period_click_count == 0:
            self.period_a_start = day
            self.period_click_count = 1
        elif self.period_click_count == 1:
            if day < self.period_a_start:
                self.period_a_end = self.period_a_start
                self.period_a_start = day
            else:
                self.period_a_end = day
            self.period_click_count = 2
        elif self.period_click_count == 2:
            self.period_b_start = day
            self.period_click_count = 3
        elif self.period_click_count == 3:
            if day < self.period_b_start:
                self.period_b_end = self.period_b_start
                self.period_b_start = day
            else:
                self.period_b_end = day
            self.period_click_count = 4
        self.usage_section.content = self._build_usage_section()
        self.page.update()

    def _compute_period_comparison(self, mode_key: str) -> dict:
        if not self.summary:
            return {}
        article_sets = (
            self.summary.usage_pick_day_article_sets
            if mode_key == USAGE_DAY_MODE_PICK
            else self.summary.usage_order_day_article_sets
        )
        available_days = sorted(article_sets.keys())

        def days_in_range(start: str, end: str) -> list[str]:
            return [d for d in available_days if start <= d <= end]

        days_a = days_in_range(self.period_a_start, self.period_a_end) if self.period_a_start and self.period_a_end else []
        days_b = days_in_range(self.period_b_start, self.period_b_end) if self.period_b_start and self.period_b_end else []

        articles_a: set[str] = set()
        for d in days_a:
            articles_a |= article_sets.get(d, frozenset())
        articles_b: set[str] = set()
        for d in days_b:
            articles_b |= article_sets.get(d, frozenset())

        common = articles_a & articles_b
        new_in_b = articles_b - articles_a
        dropped_from_a = articles_a - articles_b
        total_b = len(articles_b) or 1
        return {
            "days_a": days_a,
            "days_b": days_b,
            "total_a": len(articles_a),
            "total_b": len(articles_b),
            "common": len(common),
            "new_in_b": len(new_in_b),
            "dropped_from_a": len(dropped_from_a),
            "overlap_pct": 100 * len(common) / total_b,
            "new_pct": 100 * len(new_in_b) / total_b,
        }

    def _build_period_comparison_card(self, mode_key: str) -> ft.Control:
        comp = self._compute_period_comparison(mode_key)
        ready = comp and comp.get("days_a") and comp.get("days_b")
        if not ready:
            hints = {
                0: "Klicka på en dag i grafen – Period A start",
                1: "Klicka på en dag – Period A slut",
                2: "Klicka på en dag – Period B start",
                3: "Klicka på en dag – Period B slut",
            }
            hint = hints.get(self.period_click_count, "")
            return ft.Container(
                padding=16,
                border_radius=12,
                bgcolor=ft.Colors.BLUE_GREY_50,
                border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
                content=ft.Column([
                    ft.Text("Periodjämförelse", size=15, weight=ft.FontWeight.W_600),
                    ft.Text(hint, size=13, color=ft.Colors.BLUE_GREY_700),
                ], spacing=6),
            )

        return ft.Container(
            padding=16,
            border_radius=12,
            bgcolor=ft.Colors.WHITE,
            border=ft.border.all(1, ft.Colors.BLUE_GREY_100),
            content=ft.Column([
                ft.Text("Periodjämförelse", size=15, weight=ft.FontWeight.W_600),
                ft.Row([
                    ft.Container(
                        expand=True, padding=12, border_radius=8,
                        bgcolor=ft.Colors.BLUE_50,
                        border=ft.border.all(1, ft.Colors.BLUE_200),
                        content=ft.Column([
                            ft.Text(f"Period A  {comp['days_a'][0][5:]} – {comp['days_a'][-1][5:]}", size=12, color=ft.Colors.BLUE_GREY_700),
                            ft.Text(str(comp["total_a"]), size=26, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE_700),
                            ft.Text("unika artiklar", size=11, color=ft.Colors.BLUE_GREY_600),
                            ft.Text(f"{len(comp['days_a'])} dagar", size=11, color=ft.Colors.BLUE_GREY_600),
                        ], spacing=2),
                    ),
                    ft.Container(
                        expand=True, padding=12, border_radius=8,
                        bgcolor=ft.Colors.ORANGE_50,
                        border=ft.border.all(1, ft.Colors.ORANGE_200),
                        content=ft.Column([
                            ft.Text(f"Period B  {comp['days_b'][0][5:]} – {comp['days_b'][-1][5:]}", size=12, color=ft.Colors.BLUE_GREY_700),
                            ft.Text(str(comp["total_b"]), size=26, weight=ft.FontWeight.BOLD, color=ft.Colors.ORANGE_700),
                            ft.Text("unika artiklar", size=11, color=ft.Colors.BLUE_GREY_600),
                            ft.Text(f"{len(comp['days_b'])} dagar", size=11, color=ft.Colors.BLUE_GREY_600),
                        ], spacing=2),
                    ),
                ], spacing=12),
                ft.Row([
                    ft.Container(
                        expand=True, padding=12, border_radius=8,
                        bgcolor=ft.Colors.GREEN_50,
                        border=ft.border.all(1, ft.Colors.GREEN_200),
                        content=ft.Column([
                            ft.Text("Gemensamt (A ∩ B)", size=12, color=ft.Colors.BLUE_GREY_700),
                            ft.Text(str(comp["common"]), size=22, weight=ft.FontWeight.BOLD, color=ft.Colors.GREEN_700),
                            ft.Text(f"{format_percent(comp['overlap_pct'])} % av B", size=11, color=ft.Colors.BLUE_GREY_600),
                        ], spacing=2),
                    ),
                    ft.Container(
                        expand=True, padding=12, border_radius=8,
                        bgcolor=ft.Colors.BLUE_GREY_50,
                        border=ft.border.all(1, ft.Colors.BLUE_GREY_200),
                        content=ft.Column([
                            ft.Text("Nytt i B (ej i A)", size=12, color=ft.Colors.BLUE_GREY_700),
                            ft.Text(str(comp["new_in_b"]), size=22, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE_GREY_700),
                            ft.Text(f"{format_percent(comp['new_pct'])} % av B", size=11, color=ft.Colors.BLUE_GREY_600),
                        ], spacing=2),
                    ),
                    ft.Container(
                        expand=True, padding=12, border_radius=8,
                        bgcolor=ft.Colors.RED_50,
                        border=ft.border.all(1, ft.Colors.RED_100),
                        content=ft.Column([
                            ft.Text("Bortfallet från A (ej i B)", size=12, color=ft.Colors.BLUE_GREY_700),
                            ft.Text(str(comp["dropped_from_a"]), size=22, weight=ft.FontWeight.BOLD, color=ft.Colors.RED_700),
                            ft.Text("artiklar", size=11, color=ft.Colors.BLUE_GREY_600),
                        ], spacing=2),
                    ),
                ], spacing=12),
            ], spacing=12),
        )

    def _export_move_out(self, _) -> None:
        if not self.efficiency:
            self._show_message("Ingen data att exportera.")
            return
        try:
            if self.active_bolag == BOLAG_BADA:
                articles = self.efficiency.recommendations_move_out
                label = "alla"
            else:
                owner = OWNER_GRANNGARDEN if self.active_bolag == BOLAG_GG else OWNER_MESTERGRUPPEN
                articles = [a for a in self.efficiency.recommendations_move_out if a.owner == owner]
                label = owner
            path = export_efficiency_move_out(articles, label, EXPORT_DIR)
            self._show_message(f"Exporterad: {path.name}")
        except Exception as exc:
            self._show_message(f"Export misslyckades: {exc}")

    def _export_missing(self, _) -> None:
        if not self.efficiency:
            self._show_message("Ingen data att exportera.")
            return
        try:
            if self.active_bolag == BOLAG_BADA:
                missing = self.efficiency.recommendations_missing
                label = "alla"
            else:
                missing = [m for m in self.efficiency.recommendations_missing if m.get("bolag") == self.active_bolag]
                label = self.active_bolag
            path = export_efficiency_missing(missing, label, EXPORT_DIR)
            self._show_message(f"Exporterad: {path.name}")
        except Exception as exc:
            self._show_message(f"Export misslyckades: {exc}")

    def _show_message(self, message: str) -> None:
        snack = ft.SnackBar(content=ft.Text(message), open=True)
        self.page.overlay.append(snack)
        self.page.update()


def main(page: ft.Page) -> None:
    dashboard = LagerplatsDashboard(page)
    dashboard.build()


if __name__ == "__main__":
    ft.run(main)

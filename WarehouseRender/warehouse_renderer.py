"""
Render a warehouse overview from a semicolon separated CSV file.

The first CSV row is treated as a top label row. The remaining rows are
rendered as the warehouse layout.
"""

import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

CW = 0.38
CH = 0.32
L_W = CW * 0.035
ROW_SEP_H = CH * 0.06
BLANK_ROW_H = CH * 0.10
GAP = 0.012
TOP_PAD = 0.10
BOTTOM_PAD = 0.30

COLOR_CELL = "#9E9E9E"
COLOR_BALK = "#212121"
COLOR_STALLAG_SEP = "#050505"
COLOR_ROW_SEP = "#050505"

FONT_SIZE = 3.0
SHOW_LABELS = True
HAS_TOP_LABEL_ROW = True


def read_csv(path):
    with open(path, encoding="utf-8-sig") as handle:
        content = handle.read()
    lines = content.replace("\r\n", "\n").replace("\r", "\n").strip().split("\n")
    return [line.split(";") for line in lines]


def get_slot(code):
    code = code.strip().upper()
    if code.endswith("A"):
        return "A"
    if code.endswith("B"):
        return "B"
    return ""


def base_id(code):
    return code.strip().upper().rstrip("AB")


def is_sep_row(row):
    vals = [value.strip() for value in row if value.strip()]
    return bool(vals) and all(value in ("H", "-", "L", "X") for value in vals) and any(
        value in ("H", "-") for value in vals
    )


def is_blank_row(row):
    return all(value.strip() in ("X", "") for value in row)


def is_v_row(row):
    vals = [value.strip() for value in row if value.strip()]
    return bool(vals) and all(value in ("V", "X") for value in vals) and "V" in vals


def draw_rect(ax, x, y, w, h, color, label):
    ax.add_patch(
        FancyBboxPatch(
            (x + 0.004, y + 0.003),
            w - 0.008,
            h - 0.006,
            boxstyle="round,pad=0.002",
            facecolor=color,
            edgecolor="white",
            linewidth=0.25,
        )
    )
    if SHOW_LABELS and label:
        ax.text(
            x + w / 2,
            y + h / 2,
            label,
            ha="center",
            va="center",
            fontsize=FONT_SIZE,
            color="white",
            fontweight="bold",
            clip_on=True,
        )


def split_rows(rows, n_cols):
    pad = lambda row: (row + [""] * n_cols)[:n_cols]
    if not rows:
        return None, []
    if HAS_TOP_LABEL_ROW:
        return pad(rows[0]), [pad(row) for row in rows[1:]]
    return None, [pad(row) for row in rows]


def build_pair_maps(data_rows, n_cols):
    pair_map = {}
    pair_map_ab = {}
    blocked = {"X", "", "H", "-", "B", "L"}

    for row in data_rows:
        for col in range(n_cols - 1):
            left = row[col].strip()
            right = row[col + 1].strip()
            if left in blocked or right in blocked:
                continue

            left_base = base_id(left)
            right_base = base_id(right)
            if left_base != right_base or len(left_base) <= 1:
                continue

            left_slot = get_slot(left)
            right_slot = get_slot(right)
            if left_slot == "B" and right_slot == "A":
                pair_map[col] = col + 1
            elif left_slot == "A" and right_slot == "B":
                pair_map_ab[col] = col + 1

    return pair_map, pair_map_ab


def find_l_cols(data_rows, n_cols):
    l_cols = set()
    for col in range(n_cols):
        has_l = False
        only_separator_values = True
        for row in data_rows:
            value = row[col].strip()
            if value == "L":
                has_l = True
            elif value not in ("X", "", "H", "-"):
                only_separator_values = False
                break
        if has_l and only_separator_values:
            l_cols.add(col)
    return l_cols


def build_col_positions(n_cols, skip_cols, l_cols):
    no_gap_after = set()
    for col in range(n_cols):
        if col in skip_cols or col in l_cols:
            continue

        next_col = col + 1
        while next_col < n_cols and next_col in skip_cols:
            next_col += 1

        if next_col < n_cols and next_col in l_cols:
            no_gap_after.add(col)

    col_x = {}
    x = 0.0
    for col in range(n_cols):
        if col in skip_cols:
            col_x[col] = col_x.get(col - 1, 0.0)
            continue

        col_x[col] = x
        if col in l_cols:
            x += L_W
        elif col in no_gap_after:
            x += CW
        else:
            x += CW + GAP

    return col_x, x


def build_row_positions(data_rows, start_y):
    row_y = []
    y_cursor = start_y
    for row in data_rows:
        row_y.append(y_cursor)
        if is_sep_row(row) or is_v_row(row):
            y_cursor += ROW_SEP_H + GAP
        elif is_blank_row(row):
            y_cursor += BLANK_ROW_H + GAP
        else:
            y_cursor += CH + GAP
    return row_y, y_cursor


def draw_header_row(ax, header_row, col_x, skip_cols):
    if not header_row:
        return

    for col, value in enumerate(header_row):
        value = value.strip()
        if not value or value in ("X", "L", "H", "-", "B"):
            continue
        if col in skip_cols:
            continue
        draw_rect(ax, col_x[col], TOP_PAD, CW, CH, COLOR_CELL, value)


def render(csv_path, out_path):
    rows = read_csv(csv_path)
    n_cols = max(len(row) for row in rows)
    header_row, data_rows = split_rows(rows, n_cols)

    pair_map, pair_map_ab = build_pair_maps(data_rows, n_cols)
    skip_cols = set(pair_map.values()) | set(pair_map_ab.values())
    l_cols = find_l_cols(data_rows, n_cols)
    col_x, used_width = build_col_positions(n_cols, skip_cols, l_cols)
    header_col_x, header_used_width = build_col_positions(n_cols, skip_cols, set())

    data_start_y = TOP_PAD
    if header_row:
        data_start_y += CH + GAP * 2

    row_y, y_cursor = build_row_positions(data_rows, data_start_y)
    fig_w = max(used_width, header_used_width) + 0.3
    fig_h = y_cursor + BOTTOM_PAD

    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=200)
    ax.set_xlim(0, fig_w)
    ax.set_ylim(0, fig_h)
    ax.invert_yaxis()
    ax.axis("off")

    draw_header_row(ax, header_row, header_col_x, skip_cols)

    for row_index, row in enumerate(data_rows):
        y_top = row_y[row_index]

        if is_blank_row(row):
            continue

        if is_sep_row(row):
            for col in range(n_cols):
                if col in skip_cols:
                    continue

                value = row[col].strip()
                if value in ("X", ""):
                    continue

                cell_x = col_x[col]
                if col in l_cols or value == "L":
                    ax.add_patch(
                        mpatches.Rectangle(
                            (cell_x, y_top),
                            L_W,
                            ROW_SEP_H,
                            facecolor=COLOR_STALLAG_SEP,
                            edgecolor="none",
                        )
                    )
                elif value in ("H", "-"):
                    ax.add_patch(
                        mpatches.Rectangle(
                            (cell_x, y_top),
                            CW,
                            ROW_SEP_H,
                            facecolor=COLOR_ROW_SEP,
                            edgecolor="none",
                        )
                    )
            continue

        if is_v_row(row):
            ax.add_patch(
                mpatches.Rectangle(
                    (0.02, y_top),
                    fig_w - 0.04,
                    ROW_SEP_H,
                    facecolor=COLOR_ROW_SEP,
                    edgecolor="none",
                )
            )
            continue

        for col in range(n_cols):
            if col in skip_cols:
                continue

            value = row[col].strip()
            if value in ("X", "", "H", "-"):
                continue

            cell_x = col_x[col]

            if col in l_cols or value == "L":
                ax.add_patch(
                    FancyBboxPatch(
                        (cell_x, y_top),
                        L_W,
                        CH,
                        boxstyle="square,pad=0",
                        facecolor=COLOR_STALLAG_SEP,
                        edgecolor="none",
                    )
                )
                continue

            if value == "B":
                draw_rect(ax, cell_x, y_top, CW, CH, COLOR_BALK, "BALK")
                continue

            if col in pair_map:
                paired_col = pair_map[col]
                paired_value = row[paired_col].strip()
                if paired_value not in ("X", "", "H", "B", "-", "L") and base_id(value) == base_id(
                    paired_value
                ):
                    draw_rect(ax, cell_x, y_top, CW, CH / 2, COLOR_CELL, paired_value)
                    draw_rect(ax, cell_x, y_top + CH / 2, CW, CH / 2, COLOR_CELL, value)
                else:
                    draw_rect(ax, cell_x, y_top, CW, CH, COLOR_CELL, value)
            elif col in pair_map_ab:
                paired_col = pair_map_ab[col]
                paired_value = row[paired_col].strip()
                if paired_value not in ("X", "", "H", "B", "-", "L") and base_id(value) == base_id(
                    paired_value
                ):
                    draw_rect(ax, cell_x, y_top, CW, CH / 2, COLOR_CELL, value)
                    draw_rect(ax, cell_x, y_top + CH / 2, CW, CH / 2, COLOR_CELL, paired_value)
                else:
                    draw_rect(ax, cell_x, y_top, CW, CH, COLOR_CELL, value)
            else:
                draw_rect(ax, cell_x, y_top, CW, CH, COLOR_CELL, value)

    patches = [
        mpatches.Patch(color=COLOR_CELL, label="Plockplats"),
        mpatches.Patch(color=COLOR_BALK, label="Balk"),
    ]
    ax.legend(
        handles=patches,
        loc="lower right",
        fontsize=4.5,
        framealpha=0.9,
        ncol=4,
        bbox_to_anchor=(0.98, 0.0),
    )

    plt.savefig(out_path, dpi=200, bbox_inches="tight", facecolor="white", edgecolor="none")
    plt.close()
    print(f"Saved: {out_path}")


if __name__ == "__main__":
    csv_in = sys.argv[1] if len(sys.argv) > 1 else "csv.csv"
    png_out = sys.argv[2] if len(sys.argv) > 2 else "plockslinga_fixed.png"
    render(csv_in, png_out)

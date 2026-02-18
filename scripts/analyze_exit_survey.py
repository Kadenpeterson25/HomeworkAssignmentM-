#!/usr/bin/env python3
"""Deterministic analysis for MAcc core-course ranking data in a Qualtrics export."""

from __future__ import annotations

import csv
import re
import statistics
import zipfile
from dataclasses import dataclass
from pathlib import Path
import xml.etree.ElementTree as ET


NS = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
QUESTION_PREFIX = "Please place each MAcc CORE course into rank order based on which were the most and least beneficial to you?"


@dataclass(frozen=True)
class CourseSummary:
    course: str
    average_rank: float
    response_count: int


def column_index(column_ref: str) -> int:
    value = 0
    for char in column_ref:
        if not char.isalpha():
            break
        value = (value * 26) + (ord(char.upper()) - 64)
    return value


def read_sheet_rows(workbook_path: Path) -> list[dict[str, str]]:
    with zipfile.ZipFile(workbook_path) as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            shared_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in shared_root.findall("x:si", NS):
                text_parts = [(t.text or "") for t in si.findall(".//x:t", NS)]
                shared_strings.append("".join(text_parts))

        worksheet_root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))

    rows: list[dict[str, str]] = []
    for row in worksheet_root.findall("x:sheetData/x:row", NS):
        row_data: dict[str, str] = {}
        for cell in row.findall("x:c", NS):
            ref = cell.attrib.get("r", "")
            column = "".join(ch for ch in ref if ch.isalpha())
            cell_type = cell.attrib.get("t", "")

            value_element = cell.find("x:v", NS)
            inline_element = cell.find("x:is/x:t", NS)

            if inline_element is not None:
                value = inline_element.text or ""
            elif value_element is not None:
                raw = value_element.text or ""
                if cell_type == "s" and raw.isdigit():
                    value = shared_strings[int(raw)]
                else:
                    value = raw
            else:
                value = ""

            row_data[column] = value.strip()
        rows.append(row_data)
    return rows


def extract_core_rank_columns(header_row: dict[str, str]) -> dict[str, str]:
    course_by_column: dict[str, str] = {}
    for column, prompt in header_row.items():
        if QUESTION_PREFIX not in prompt:
            continue
        match = re.search(r" -\s*(.+)$", prompt)
        if not match:
            continue
        course_by_column[column] = match.group(1).strip()

    if not course_by_column:
        raise RuntimeError("Could not locate the MAcc core-course ranking question columns.")

    return dict(sorted(course_by_column.items(), key=lambda item: column_index(item[0])))


def parse_rank(value: str) -> int | None:
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned.isdigit():
        return int(cleaned)
    return None


def summarize_rankings(rows: list[dict[str, str]], course_columns: dict[str, str]) -> list[CourseSummary]:
    values_by_course: dict[str, list[int]] = {course: [] for course in course_columns.values()}

    for row in rows:
        response_id = row.get("G", "")
        if not response_id.startswith("R_"):
            continue
        for column, course in course_columns.items():
            rank_value = parse_rank(row.get(column, ""))
            if rank_value is not None:
                values_by_course[course].append(rank_value)

    summaries: list[CourseSummary] = []
    for course, values in values_by_course.items():
        if not values:
            continue
        summaries.append(
            CourseSummary(
                course=course,
                average_rank=statistics.fmean(values),
                response_count=len(values),
            )
        )

    return sorted(summaries, key=lambda x: (x.average_rank, x.course))


def write_csv(summaries: list[CourseSummary], output_file: Path) -> None:
    output_file.parent.mkdir(parents=True, exist_ok=True)
    with output_file.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["rank", "course", "average_rank", "response_count"])
        for idx, summary in enumerate(summaries, start=1):
            writer.writerow([idx, summary.course, f"{summary.average_rank:.4f}", summary.response_count])


def write_markdown(summaries: list[CourseSummary], output_file: Path) -> None:
    lines = [
        "# MAcc Core Course Benefit Ranking (2024)",
        "",
        "Lower average rank means students rated the course as more beneficial.",
        "",
        "| Rank | Course | Average Rank | Responses |",
        "|---:|---|---:|---:|",
    ]
    for idx, summary in enumerate(summaries, start=1):
        lines.append(f"| {idx} | {summary.course} | {summary.average_rank:.4f} | {summary.response_count} |")
    output_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_svg_chart(summaries: list[CourseSummary], output_file: Path) -> None:
    width = 1100
    left_margin = 420
    right_margin = 70
    top_margin = 50
    row_height = 46
    bar_height = 26
    chart_width = width - left_margin - right_margin
    max_rank = max(s.average_rank for s in summaries)
    min_rank = min(s.average_rank for s in summaries)
    value_range = max_rank - min_rank
    if value_range == 0:
        value_range = 1.0

    height = top_margin + (len(summaries) * row_height) + 60

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<style>text{font-family:Arial,sans-serif;fill:#111827}.title{font-size:24px;font-weight:700}.label{font-size:16px}.value{font-size:14px;fill:#374151}.axis{stroke:#9ca3af;stroke-width:1}.bar{fill:#2563eb}</style>',
        f'<text class="title" x="{left_margin}" y="32">MAcc Core Courses by Average Benefit Rank (Lower = Better)</text>',
        f'<line class="axis" x1="{left_margin}" y1="{top_margin-8}" x2="{left_margin}" y2="{height-30}"/>',
    ]

    for idx, summary in enumerate(summaries):
        y = top_margin + (idx * row_height)
        bar_y = y + (row_height - bar_height) / 2
        bar_length = 40 + ((summary.average_rank - min_rank) / value_range) * (chart_width - 40)
        lines.append(
            f'<text class="label" x="{left_margin-12}" y="{y+29}" text-anchor="end">{summary.course}</text>'
        )
        lines.append(
            f'<rect class="bar" x="{left_margin}" y="{bar_y:.2f}" width="{bar_length:.2f}" height="{bar_height}" rx="4" ry="4"/>'
        )
        lines.append(
            f'<text class="value" x="{left_margin + bar_length + 8:.2f}" y="{y+29}">avg {summary.average_rank:.4f} (n={summary.response_count})</text>'
        )

    lines.append("</svg>")
    output_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    workbook_path = repo_root / "grad_program_exit_survey_2024.xlsx"
    output_dir = repo_root / "outputs"

    rows = read_sheet_rows(workbook_path)
    if len(rows) < 4:
        raise RuntimeError("Workbook does not contain enough rows for Qualtrics metadata + responses.")

    question_row = rows[1]
    core_columns = extract_core_rank_columns(question_row)
    data_rows = rows[3:]
    summaries = summarize_rankings(data_rows, core_columns)

    if not summaries:
        raise RuntimeError("No ranking responses were found for MAcc core-course columns.")

    write_csv(summaries, output_dir / "macc_core_course_rankings.csv")
    write_markdown(summaries, output_dir / "macc_core_course_rankings.md")
    write_svg_chart(summaries, output_dir / "macc_core_course_rankings.svg")


if __name__ == "__main__":
    main()

"""The paper's 2009-2017 table and 2009-2025 figure come from summary.json."""

from __future__ import annotations

import copy
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from scripts import build_historical_paper as build

REPO = Path(__file__).resolve().parents[1]
SUMMARY = json.loads(
    (REPO / "web/public/data/summary.json").read_text(encoding="utf-8")
)
HISTORY = SUMMARY["historical_series"]
PAPER = (REPO / "paper/us-poverty-measurement.qmd").read_text(encoding="utf-8")
VAR = re.compile(r"\{\{< var historical\.(\w+) >\}\}")


def moved(change) -> dict:
    """A copy of the summary with one change made to it."""
    summary = copy.deepcopy(SUMMARY)
    change(summary)
    return summary


def polylines(svg: str) -> dict[str, list[list[tuple[float, float]]]]:
    """Each measure's unbroken stretches, as the points the figure draws."""
    return {
        path.get("class"): [
            [tuple(map(float, xy.split())) for xy in run.split("L")]
            for run in path.get("d").split("M")[1:]
        ]
        for path in ET.fromstring(svg).iter("{http://www.w3.org/2000/svg}path")
        if path.get("class")
    }


def section(heading: str) -> str:
    start = PAPER.index(f"\n{heading}\n")
    level = heading.split()[0]
    end = re.compile(rf"^#{{1,{len(level)}}} ", re.M).search(
        PAPER, start + len(heading) + 2
    )
    return PAPER[start : end.start()]


@pytest.mark.parametrize("name", sorted(build.outputs(SUMMARY)))
def test_paper_files_match_the_summary(name):
    # python scripts/build_historical_paper.py rewrites them.
    text = (REPO / "paper" / name).read_text(encoding="utf-8")
    assert text == build.outputs(SUMMARY)[name]


def test_a_new_rate_reaches_every_file(monkeypatch, tmp_path):
    def change(summary):
        rates = summary["historical_series"]["series"]["2009"]["spm"]
        rates["all_pct"] += 1

    before, after = (build.outputs(s) for s in (SUMMARY, moved(change)))
    assert all(before[name] != after[name] for name in before)
    changed = tmp_path / "summary.json"
    changed.write_text(json.dumps(moved(change)), encoding="utf-8")
    monkeypatch.setattr(build, "SUMMARY_JSON", changed)
    with pytest.raises(SystemExit) as stop:
        build.main(["--check"])
    assert all(name in str(stop.value) for name in before)


def test_table_prints_each_rate_under_its_own_heading():
    head, _, *body = [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in build.render_table(SUMMARY).splitlines()
        if line.startswith("|")
    ]
    measures = {
        "OPM": "opm",
        "SPM": "spm",
        "SPM, TAXSIM taxes": "spm_taxsim",
        "Anchored SPM": "spm_anchored_2019_cpi_u",
    }
    groups = {
        "all": "all_pct",
        "children": "child_pct",
        "older adults": "older_adult_pct",
    }
    assert set(measures.values()) == set(HISTORY["measures"])
    assert [row[0] for row in body if "†" in row[0]] == ["2013†"]
    assert [row[0].rstrip("†") for row in body] == list(HISTORY["series"])
    shown = set()
    for row, rates in zip(body, HISTORY["series"].values()):
        for heading, cell in zip(head[1:], row[1:], strict=True):
            # A heading that names no age group covers all people.
            name, _, group = heading.partition(", ")
            if heading in measures:
                name, group = heading, "all"
            value = rates[measures[name]][groups[group]]
            assert cell == f"{value:.2f}%", (row[0], heading)
            shown.add(measures[name])
    assert shown == set(HISTORY["measures"])


def test_figure_has_a_gap_at_each_break_and_nowhere_else():
    span = build.years(SUMMARY)
    assert span == list(range(span[0], span[-1] + 1))
    drawn = polylines(build.render_svg(SUMMARY))
    assert list(drawn) == [measure for measure, *_ in build.LINES]
    for measure, runs in drawn.items():
        starts = {
            item["to_year"]
            for item in HISTORY["comparability"]["breaks"]
            if item["line_break"] and measure in item["measures"]
        }
        lengths = [len(run) for run in runs]
        assert sum(lengths) == len(span)
        firsts = [sum(lengths[:i]) for i in range(len(runs))]
        assert {span[i] for i in firsts} == {span[0], *starts}


def test_figure_draws_every_rate_to_scale():
    drawn = polylines(build.render_svg(SUMMARY))
    points = [
        (y, build.rate(SUMMARY, measure, year))
        for measure, runs in drawn.items()
        for (_, y), year in zip(sum(runs, []), build.years(SUMMARY))
    ]
    (top, high), (bottom, low) = min(points), max(points)
    for y, value in points:
        expected = bottom + (value - low) / (high - low) * (top - bottom)
        assert y == pytest.approx(expected, abs=0.2)


def test_a_moved_break_moves_the_gap():
    def change(summary):
        for item in summary["historical_series"]["comparability"]["breaks"]:
            if item["id"] == "income_questions_2014":
                item["from_year"] -= 2
                item["to_year"] -= 2

    first = {
        measure: len(runs[0])
        for measure, runs in polylines(build.render_svg(moved(change))).items()
    }
    assert set(first.values()) == {3}


def test_caption_names_each_gap():
    figure = build.render_figure(SUMMARY)
    for letter, item in zip(
        "ABC",
        [b for b in HISTORY["comparability"]["breaks"] if b["line_break"]],
        strict=True,
    ):
        label = item["label"][0].lower() + item["label"][1:]
        years = f"{item['from_year']}–{item['to_year']}"
        only = " (SPM lines only)" if "opm" not in item["measures"] else ""
        assert f"{letter}, {label}, {years}{only}" in figure


def test_prose_takes_its_numbers_from_the_variables():
    numbers = build.variables(SUMMARY)
    # Quarto prints an unknown variable's name instead of stopping.
    assert set(VAR.findall(PAPER)) == set(numbers)
    assert PAPER.count("{{< var ") == len(VAR.findall(PAPER))
    for name in ("historical_table.md", "historical_figure.md"):
        assert f"{{{{< include _generated/{name} >}}}}" in PAPER
    for heading in (
        "## Census's 2009–2017 files",
        "# Poverty rates from 2009 to 2025",
    ):
        # No rate or gap is typed into these sections.
        assert not re.search(r"\d\.\d", section(heading))


def test_the_paper_compares_its_spm_rates_with_censuss_own():
    census = json.loads(build.CENSUS_SPM_JSON.read_text(encoding="utf-8"))
    rates = census["rate_pct"]["values"]
    counts = census["poor_thousands"]["values"]
    ours = {year: item["spm"] for year, item in HISTORY["series"].items()}
    assert list(rates) == list(counts) == list(ours)
    # The text says every count matches to the nearest thousand.
    for year, count in counts.items():
        assert round(ours[year]["poor_thousands"]) == count, year
    # Census's two rows for 2013 and 2017 give the old way in both sources.
    for item in build.line_breaks(SUMMARY):
        for effect in item["published_effects"]:
            if effect["measure"] == "spm" and str(effect["year"]) in rates:
                assert rates[str(effect["year"])] == effect["old_pct"]
    words = build.census_comparison(SUMMARY)
    off = [y for y in rates if round(ours[y]["all_pct"], 1) != rates[y]]
    assert words["census_spm_years"] == build.NUMBER_WORDS[len(rates)]
    assert (
        words["census_spm_same"] == build.NUMBER_WORDS[len(rates) - len(off)]
    )

    def change(summary):
        series = summary["historical_series"]["series"]
        series["2015"]["spm"]["all_pct"] = rates["2015"] + 1

    after = build.census_comparison(moved(change))
    assert after["census_spm_gap"] == "1.00"
    assert after["census_spm_same"] != words["census_spm_same"]


def test_the_abstract_names_the_breaks_in_the_data():
    abstract = " ".join(PAPER.split("\n---\n")[0].split())
    for item in build.line_breaks(SUMMARY):
        years = f"between {item['from_year']} and {item['to_year']}"
        assert years in abstract


def test_one_number_serves_a_year_census_printed_the_same_both_ways():
    numbers = build.variables(SUMMARY)
    assert "census_opm_2017_both" in numbers

    def change(summary):
        for item in build.line_breaks(summary):
            for effect in item["published_effects"]:
                effect["new_pct"] = effect["old_pct"] + 1

    after = build.variables(moved(change))
    assert not [name for name in after if name.endswith("_both")]
    assert {"census_opm_2017_old", "census_opm_2017_new"} <= set(after)


def test_figures_as_of_line_matches_the_sites_data_version():
    app = (REPO / "web/src/App.jsx").read_text(encoding="utf-8")
    version = re.search(r'DATA_VERSION = \{ figures: "([^"]+)"', app)[1]
    date = build._date(version[:10])
    assert f"**Figures as of {date}** (data version `{version}`)" in PAPER


def test_paper_no_longer_says_earlier_years_are_to_come():
    assert "reference years 2014–2017" not in PAPER
    assert "2018–2025 trends by overall" not in PAPER


def test_render_copies_both_formats_to_the_site(monkeypatch, tmp_path):
    paper = tmp_path / "paper"
    (paper / "_generated").mkdir(parents=True)
    copies = {
        "a.html": tmp_path / "site.html",
        "a.pdf": tmp_path / "site.pdf",
    }
    ran = []

    def quarto(command, check):
        ran.append(command)
        for name in copies:
            (paper / name).write_text(name, encoding="utf-8")

    monkeypatch.setattr(build, "PAPER_DIR", paper)
    monkeypatch.setattr(build, "WEB_COPIES", copies)
    monkeypatch.setattr(build.subprocess, "run", quarto)
    build.main(["--render"])
    assert ran == [["quarto", "render", str(paper)]]
    for name, copied in copies.items():
        assert copied.read_text(encoding="utf-8") == name
    for name, text in build.outputs(SUMMARY).items():
        assert (paper / name).read_text(encoding="utf-8") == text

"""The paper's 2009-2017 table and 2009-2025 figure come from summary.json."""

from __future__ import annotations

import copy
import datetime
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


# Where each measure's rates sit in summary.json, spelled out here so these
# tests don't lean on the script's own lookup.
LATER = {
    "opm": ("presets", "opm"),
    "spm": ("presets", "spm"),
    "spm_anchored_2019_cpi_u": ("presets", "spm_anchored_2019_cpi_u"),
    "spm_taxsim": ("model_comparisons", "spm_taxsim"),
}
LEGEND = {
    "Official (OPM)": "opm",
    "Anchored SPM": "spm_anchored_2019_cpi_u",
    "SPM": "spm",
}
SVG = "{http://www.w3.org/2000/svg}"


def stored(measure: str, year: int, field: str = "all_pct") -> float:
    """A rate read straight from summary.json."""
    if year < 2018:
        return HISTORY["series"][str(year)][measure][field]
    section, preset = LATER[measure]
    return SUMMARY[section][str(year)][preset][field]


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
        for path in ET.fromstring(svg).iter(f"{SVG}path")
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


def number(element, name: str) -> float:
    return float(element.get(name))


def markers(root) -> list[tuple[str, str, float, float]]:
    """Each marker's shape, color and center, the legend's included."""
    found = []
    for item in root:
        tag = item.tag.removeprefix(SVG)
        if tag == "rect" and item.get("stroke"):
            half = number(item, "width") / 2
            x, y = number(item, "x") + half, number(item, "y") + half
            found.append(("square", item.get("stroke"), x, y))
        elif tag == "circle":
            x, y = number(item, "cx"), number(item, "cy")
            found.append(("circle", item.get("fill"), x, y))
        elif tag == "path" and item.get("d").endswith("Z"):
            tip = item.get("d")[1:].split("L")[0]
            x, y = map(float, tip.split())
            found.append(("triangle", item.get("fill"), x, y + 4.4))
    return found


def test_figure_reads_back_as_the_stored_rates():
    """Read the drawing as a reader does: by its labels, legend and colors."""
    root = ET.fromstring(build.render_svg(SUMMARY))
    texts = [
        (item.text, number(item, "x"), number(item, "y"))
        for item in root.iter(f"{SVG}text")
    ]

    # The percent labels, each beside a grid line.
    grid = sorted(
        float(path.get("d")[1:].split("H")[0].split()[1])
        for path in root.iter(f"{SVG}path")
        if re.fullmatch(r"M[\d.]+ [\d.]+H[\d.]+", path.get("d"))
    )
    labels = sorted(
        (y, int(text[:-1])) for text, _, y in texts if text.endswith("%")
    )
    assert len(labels) == len(grid) > 2
    for line, (y, _) in zip(grid, labels):
        assert y - line == pytest.approx(4, abs=0.11)
    (top, high), (bottom, low) = (
        (grid[0], labels[0][1]),
        (grid[-1], labels[-1][1]),
    )

    def percent(y: float) -> float:
        return low + (bottom - y) / (bottom - top) * (high - low)

    for line, (_, value) in zip(grid, labels):
        assert percent(line) == pytest.approx(value, abs=0.01)

    # The year labels, left to right.
    x_of = {
        int(text): x for text, x, _ in texts if re.fullmatch(r"\d{4}", text)
    }
    assert sorted(x_of, key=x_of.get) == list(range(2009, 2026))

    # Each legend name, through its color, to a line and its markers.
    keys = {
        float(path.get("d")[1:].split()[0]): path.get("stroke")
        for path in root.iter(f"{SVG}path")
        if re.fullmatch(r"M[\d.]+ 16h26", path.get("d"))
    }
    lines = {
        path.get("stroke"): [
            tuple(map(float, xy.split()))
            for xy in re.split("[ML]", path.get("d"))[1:]
        ]
        for path in root.iter(f"{SVG}path")
        if path.get("fill") == "none"
    }
    names = {
        text: x
        for text, x, y in texts
        if y == 20 and not re.fullmatch(r"\d{4}|\d+%", text)
    }
    assert set(names) == set(LEGEND)
    assert len(keys) == len(lines) == len(LEGEND)
    drawn = markers(root)
    for name, measure in LEGEND.items():
        color = keys[max(x for x in keys if x < names[name])]
        points = lines[color]
        assert len(points) == len(x_of)
        for (x, y), (year, label_x) in zip(points, sorted(x_of.items())):
            assert x == pytest.approx(label_x, abs=0.11), (name, year)
            # A tenth of a pixel is 0.005 points.
            assert percent(y) == pytest.approx(
                stored(measure, year), abs=0.01
            ), (name, year)
        mine = [m for m in drawn if m[1] == color]
        assert len({shape for shape, *_ in mine}) == 1
        in_legend = [m for m in mine if m[3] == pytest.approx(16, abs=0.11)]
        assert len(in_legend) == 1
        on_line = sorted(m[2:] for m in mine if m not in in_legend)
        assert len(on_line) == len(points)
        for marker, point in zip(on_line, points):
            assert marker == pytest.approx(point, abs=0.16), name

    # Each shaded band, between the two years its break divides.
    bands = [
        (number(item, "x"), number(item, "x") + number(item, "width"))
        for item in root.iter(f"{SVG}rect")
        if item.get("class") == "gap"
    ]
    letters = [(text, x) for text, x, _ in texts if text in "ABC"]
    breaks = [b for b in HISTORY["comparability"]["breaks"] if b["line_break"]]
    for (left, right), (letter, x), expected, item in zip(
        bands, letters, "ABC", breaks, strict=True
    ):
        assert letter == expected
        assert x_of[item["from_year"]] < left < x < right
        assert right < x_of[item["to_year"]]
        assert item["to_year"] == item["from_year"] + 1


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
    printed = census["rate_pct"]["values"]
    rates = printed["all_pct"]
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
    # Every age group in Table B-2, against ours.
    fields = {"all_pct", "child_pct", "working_age_pct", "older_adult_pct"}
    assert set(printed) == fields
    compared = build.census_comparison(SUMMARY)
    assert set(compared) == fields
    for field, theirs in printed.items():
        assert list(theirs) == list(ours)
        gaps = [abs(ours[y][field] - theirs[y]) for y in theirs]
        same = [y for y in theirs if round(ours[y][field], 1) == theirs[y]]
        assert compared[field]["years"] == len(theirs)
        assert compared[field]["same"] == len(same), field
        assert compared[field]["gap"] == pytest.approx(max(gaps)), field

    def change(summary):
        series = summary["historical_series"]["series"]
        series["2016"]["spm"]["child_pct"] = printed["child_pct"]["2016"] + 1

    after = build.census_comparison(moved(change))
    assert after["child_pct"]["gap"] == pytest.approx(1)
    assert after["child_pct"]["same"] == compared["child_pct"]["same"] - 1
    assert after["all_pct"] == compared["all_pct"]


def test_the_variables_hold_the_measure_they_name():
    """Recompute the prose's rates and gaps straight from summary.json."""
    numbers = build.variables(SUMMARY)
    early, late = range(2009, 2018), range(2018, 2026)
    assert HISTORY["reference_years"] == list(early)
    assert SUMMARY["reference_years"] == list(late)
    rates = {
        name: name.split("_")
        for name in numbers
        if re.fullmatch(r"(opm|spm)_\d{4}", name)
    }
    assert set(rates) == {
        *(f"{m}_{y}" for m in ("opm", "spm") for y in (2009, 2013, 2014)),
        *(f"{m}_{y}" for m in ("opm", "spm") for y in (2017, 2020)),
        "spm_2018",
    }
    for name, (measure, year) in rates.items():
        assert numbers[name] == f"{stored(measure, int(year)):.2f}", name

    def widest(years, field):
        gaps = [
            stored("spm_taxsim", y, field) - stored("spm", y, field)
            for y in years
        ]
        return f"{max(map(abs, gaps)):.2f}"

    assert numbers["taxsim_gap"] == widest(early, "all_pct")
    assert numbers["taxsim_gap_later"] == widest(late, "all_pct")
    assert numbers["taxsim_gap_children"] == widest(early, "child_pct")
    assert numbers["taxsim_gap_children_later"] == widest(late, "child_pct")

    census = json.loads(build.CENSUS_SPM_JSON.read_text(encoding="utf-8"))
    words = "zero one two three four five six seven eight nine".split()
    assert numbers["census_spm_years"] == words[len(early)]
    for field, ending in (("all_pct", ""), ("child_pct", "_children")):
        printed = census["rate_pct"]["values"][field]
        ours = {year: stored("spm", int(year), field) for year in printed}
        same = [y for y in printed if round(ours[y], 1) == printed[y]]
        gap = max(abs(ours[y] - printed[y]) for y in printed)
        assert numbers[f"census_spm_same{ending}"] == words[len(same)]
        assert numbers[f"census_spm_gap{ending}"] == f"{gap:.2f}"


def test_comparison_sentences_name_the_people_they_cover():
    text = " ".join(PAPER.split())
    var = "{{{{< var historical.{} >}}}}".format
    assert (
        "For all people, our rates round to the same figure in "
        f"{var('census_spm_same')} of the {var('census_spm_years')} years, "
        "and the largest gap from the rate Census prints is "
        f"{var('census_spm_gap')} pp. For children, "
        f"they do so in {var('census_spm_same_children')} of the "
        f"{var('census_spm_years')}, and the largest gap from the rate "
        "Census prints is "
        f"{var('census_spm_gap_children')} pp. Census computes its published "
        "rates from internal files. The public files we use top-code some "
        "incomes and expenses: they hide the highest amounts."
    ) in text
    assert (
        "moves the SPM rate for all people by at most about "
        f"{var('taxsim_gap')} pp in any year from 2009 to 2017 and "
        f"{var('taxsim_gap_later')} pp from 2018 to 2025. It moves "
        f"the rate for children by at most about {var('taxsim_gap_children')} pp "
        f"from 2009 to 2017 and {var('taxsim_gap_children_later')} pp from "
        "2018 to 2025."
    ) in text
    assert (
        f"Our 2020 rates keep the survey file's weights and come to "
        f"{var('opm_2020')} and {var('spm_2020')} percent."
    ) in text


def test_the_anchored_change_comes_from_unrounded_rates():
    measure = "spm_anchored_2019_cpi_u"
    change = stored(measure, 2025) - stored(measure, 2019)
    text = " ".join(PAPER.split())
    # The abstract and the findings each print it once.
    found = re.findall(r"into a \**(-\d\.\d\d) pp decline", text)
    assert found == [f"{change:.2f}"] * 2


def test_caption_names_the_pull_request_beside_the_commit():
    commit = HISTORY["versions"]["povcalc_commit"]
    table = build.render_table(SUMMARY)
    assert (
        f"commit `{commit[:7]}` ([pull request 82]"
        "(https://github.com/PolicyEngine/povcalc/pull/82))"
    ) in table

    def change(summary):
        summary["historical_series"]["versions"]["povcalc_commit"] = "0" * 40

    # A rebuild from another commit must say which pull request holds it.
    with pytest.raises(SystemExit, match="PULL_REQUESTS"):
        build.render_table(moved(change))


def test_the_abstract_names_the_breaks_in_the_data():
    abstract = " ".join(PAPER.split("\n---\n")[0].split())
    for item in build.line_breaks(SUMMARY):
        years = f"between {item['from_year']} and {item['to_year']}"
        assert years in abstract


def test_the_introduction_says_the_spm_method_changed():
    text = " ".join(section("# Introduction").split())
    # It compares 2019 with 2020 and later, across the revised method.
    assert (
        "Census revised the SPM's method starting with the 2020 rates; as "
        "first published, the revision moved the 2019 rate from "
        "{{< var historical.census_spm_2019_old >}} to "
        "{{< var historical.census_spm_2019_new >}} percent"
    ) in text


def test_the_paper_and_the_site_warn_about_the_same_pandemic_years():
    (note,) = (
        n
        for n in HISTORY["comparability"]["year_notes"]
        if n["id"] == "nonresponse_2019"
    )
    years = range(note["year"], note["through_year"] + 1)
    listed = build._listed([str(year) for year in years])
    warning = (
        f"Census advises caution when comparing {listed} with other years"
    )
    for heading in (
        "# Methodological series breaks (2009–2025)",
        "# Poverty rates from 2009 to 2025",
    ):
        assert warning in " ".join(section(heading).split()), heading


def test_the_paper_and_the_site_say_the_same_about_federal_retirement():
    site = HISTORY["measures"]["spm_taxsim"]["note"]
    paper = " ".join(PAPER.split())
    for text, line in ((site, "line"), (paper, "series")):
        assert (
            "Census's payroll-tax amount also includes what federal "
            "employees pay toward their own retirement. TAXSIM's payroll tax "
            f"leaves those contributions out, so this {line} "
        ) in text
        assert "subtract them from income." in text
    assert "In the 2009 to 2017 files, Census's payroll-tax" in site
    # The paper's series runs through 2025, so it names every year affected.
    assert (
        "In the files through reference year 2020, Census's payroll-tax"
    ) in paper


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
    # The date under the title is the same day.
    printed = re.search(r'^date: "([^"]+)"$', PAPER, re.M)[1]
    titled = datetime.datetime.strptime(printed, "%B %d, %Y").date()
    assert build._date(titled.isoformat()) == date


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

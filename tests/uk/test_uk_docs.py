"""Keep the UK docs and the UK paper in step with the code and the receipt.

Checks whose input belongs to another piece (the spec, the reference JSON,
the receipt, the fixture) skip while that input is missing; checks on the
docs themselves always run. No check needs policyengine-uk or a network.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "uk"
METHODOLOGY = DOCS / "methodology.md"
README = ROOT / "README.md"
PAPER = ROOT / "paper" / "uk-poverty-measurement.qmd"
BIB = ROOT / "paper" / "references-uk.bib"
GENERATOR = ROOT / "paper" / "_generate_uk_tables.py"
GENERATED = ROOT / "paper" / "_generated"
RECEIPT = ROOT / "povcalc" / "uk" / "data" / "receipt_uk.json"
UK_DATA = ROOT / "povcalc" / "uk" / "data"
WEB_REFERENCE = ROOT / "web" / "public" / "data" / "uk" / "reference.json"
SOURCES_README = ROOT / "data" / "uk_benchmark_sources" / "README.md"
FIXTURE = ROOT / "tests" / "fixtures" / "uk" / "units_uk_fixture.json"
UK_README_HEADING = "## United Kingdom"
DOC_FILES = ("methodology.md", "data-and-licensing.md", "verification.md")
# Links to these hosts name the project itself, not a statistical source.
PROJECT_HOSTS = (
    "https://github.com/PolicyEngine/",
    "https://policyengine.org",
    "https://www.policyengine.org",
)
URL = re.compile(r"https?://[^\s)\]>\"'`}]+")
# A typed result: a percentage, a percentage-point gap or a £ amount.
FIGURE = re.compile(
    r"(?<![\w.])\d[\d,]*(?:\.\d+)?\s?(?:%|pp\b|percentage points?)"
    r"|£\s?\d[\d,]*(?:\.\d+)?"
)
FENCE = re.compile(r"```.*?```", re.S)


def _load_generator():
    spec = importlib.util.spec_from_file_location("uk_tables", GENERATOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _doc_texts() -> dict[str, str]:
    texts = {name: (DOCS / name).read_text("utf-8") for name in DOC_FILES}
    texts["README.md (UK section)"] = _readme_uk_section()
    if PAPER.exists():
        texts[PAPER.name] = PAPER.read_text("utf-8")
    if BIB.exists():
        texts[BIB.name] = BIB.read_text("utf-8")
    return texts


def _readme_uk_section() -> str:
    text = README.read_text("utf-8")
    assert UK_README_HEADING in text, "README has no UK section"
    section = text.split(UK_README_HEADING, 1)[1]
    following = re.search(r"^## ", section, re.M)
    return section[: following.start()] if following else section


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def _normalise(url: str) -> str:
    return url.split("#", 1)[0].rstrip("/.,;")


def _recorded_urls() -> set[str]:
    urls: set[str] = set()
    for path in sorted(UK_DATA.glob("*.json")):
        if path.name == "receipt_uk.json":
            continue
        data = json.loads(path.read_text("utf-8"))
        for text in _strings(data):
            urls.update(_normalise(u) for u in URL.findall(text))
    if WEB_REFERENCE.exists():
        data = json.loads(WEB_REFERENCE.read_text("utf-8"))
        for text in _strings(data):
            urls.update(_normalise(u) for u in URL.findall(text))
    if SOURCES_README.exists():
        text = SOURCES_README.read_text("utf-8")
        urls.update(_normalise(u) for u in URL.findall(text))
    return urls


def _spec_module():
    return pytest.importorskip(
        "povcalc.uk.spec", reason="povcalc.uk.spec (piece 3) not present"
    )


def test_docs_exist():
    for name in DOC_FILES:
        assert (DOCS / name).is_file(), name
    _readme_uk_section()


def test_methodology_names_every_preset():
    module = _spec_module()
    presets = getattr(module, "UK_PRESET_KEYS", None) or list(
        module.UK_PRESETS
    )
    text = METHODOLOGY.read_text("utf-8")
    missing = [key for key in presets if f"`{key}`" not in text]
    assert not missing, f"presets missing from methodology.md: {missing}"


def test_methodology_names_every_spec_field():
    spec = _spec_module().UKPovertyMeasure
    text = METHODOLOGY.read_text("utf-8")
    missing = [
        f.name for f in dataclasses.fields(spec) if f"`{f.name}`" not in text
    ]
    assert not missing, f"spec fields missing from methodology.md: {missing}"


def test_methodology_names_every_component_column():
    path = UK_DATA / "hbai_component_groups.json"
    if not path.exists():
        pytest.skip("hbai_component_groups.json (piece 1) not present")
    data = json.loads(path.read_text("utf-8"))
    groups = data.get("component_groups", data.get("groups", data))
    columns = [k for k in groups if not k.startswith(("_", "$"))]
    columns = [c for c in columns if isinstance(groups[c], dict)]
    text = METHODOLOGY.read_text("utf-8")
    missing = [c for c in columns if f"`{c}`" not in text]
    assert not missing, f"columns missing from methodology.md: {missing}"


def test_every_external_link_is_a_recorded_source():
    found: dict[str, set[str]] = {}
    for name, text in _doc_texts().items():
        for url in URL.findall(text):
            url = _normalise(url)
            if url.startswith(PROJECT_HOSTS):
                continue
            found.setdefault(url, set()).add(name)
    if not found:
        return
    recorded = _recorded_urls()
    if not recorded:
        pytest.skip("no UK reference JSON (piece 2) to check links against")
    stray = {u: sorted(n) for u, n in found.items() if u not in recorded}
    assert not stray, f"links not recorded as a source: {stray}"


def test_docs_type_no_figures():
    """Results reach the docs only through the generated tables."""
    allowed = set()
    for path in GENERATED.glob("uk_*.md"):
        allowed.update(FIGURE.findall(path.read_text("utf-8")))
    typed = {}
    for name, text in _doc_texts().items():
        if name.endswith(".bib"):
            continue
        prose = FENCE.sub("", text)
        bad = [f for f in FIGURE.findall(prose) if f not in allowed]
        if bad:
            typed[name] = bad
    assert not typed, f"figures typed into prose: {typed}"


def test_generated_tables_match_the_receipt():
    generator = _load_generator()
    receipt = generator.load_receipt(RECEIPT)
    if receipt is not None and not receipt.get("synthetic"):
        pytest.fail("committed receipt_uk.json must be a synthetic build")
    expected = generator.render_tables(receipt)
    for name, text in expected.items():
        path = GENERATED / name
        assert path.exists(), (
            f"run python paper/_generate_uk_tables.py ({name})"
        )
        assert path.read_text("utf-8") == text, (
            f"{name} is stale: run python paper/_generate_uk_tables.py"
        )
    if receipt is None:
        pytest.skip("receipt_uk.json (piece 4) not present; tables pending")


def test_generator_refuses_real_receipt_in_paper_tree(tmp_path):
    generator = _load_generator()
    receipt = tmp_path / "receipt_uk.json"
    receipt.write_text(json.dumps({"synthetic": False}), "utf-8")
    assert generator.main(["--receipt", str(receipt)]) == 2
    out = tmp_path / "tables"
    assert generator.main(["--receipt", str(receipt), "--out", str(out)]) == 0
    status = (out / "uk_status.md").read_text("utf-8")
    assert generator.REAL_BANNER in status


def test_generator_marks_synthetic_receipts():
    generator = _load_generator()
    receipt = {
        "synthetic": True,
        "presets": {"2024": {"hbai_relative_ahc": {"all_pct": 1.5}}},
    }
    tables = generator.render_tables(receipt)
    assert set(tables) == set(generator.OUTPUT_NAMES)
    for text in tables.values():
        assert generator.SYNTHETIC_BANNER in text
    assert "`hbai_relative_ahc`" in tables["uk_presets.md"]
    assert "1.50" in tables["uk_presets.md"]


def test_paper_includes_every_generated_table():
    if not PAPER.exists():
        pytest.skip("UK paper not written")
    text = PAPER.read_text("utf-8")
    generator = _load_generator()
    for name in generator.OUTPUT_NAMES:
        assert f"_generated/{name}" in text, name


def test_paper_citations_resolve():
    if not PAPER.exists():
        pytest.skip("UK paper not written")
    keys = set(re.findall(r"@\w+\{([^,]+),", BIB.read_text("utf-8")))
    body = FENCE.sub("", PAPER.read_text("utf-8"))
    cited = set(re.findall(r"\[-?@([\w:-]+)", body))
    cited |= set(re.findall(r";\s*-?@([\w:-]+)", body))
    assert cited <= keys, f"unresolved citations: {sorted(cited - keys)}"


def test_readme_quickstart_runs_on_synthetic_fixture():
    pytest.importorskip("numpy")
    try:
        import povcalc.uk  # noqa: F401
    except ImportError as error:
        pytest.skip(f"povcalc.uk not importable: {error}")
    if not FIXTURE.exists():
        pytest.skip("synthetic fixture (piece 1) not present")
    section = _readme_uk_section()
    # Fenced as ``py``: the US suite requires exactly one ``python`` block
    # in the README (tests/test_export_invariants.py).
    blocks = re.findall(r"```py\n(.*?)```", section, re.S)
    assert blocks, "README UK section has no Python quickstart"
    code = blocks[0]
    assert "units_uk_fixture.json" in code, "quickstart must pin the fixture"
    namespace = {"__name__": "uk_quickstart"}
    import contextlib
    import io
    import os

    cwd = os.getcwd()
    os.chdir(ROOT)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            exec(compile(code, "README.md", "exec"), namespace)
    finally:
        os.chdir(cwd)

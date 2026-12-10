"""Record every versioned browser data file in summary.json.

After building administrative benchmarks or Microcosm bundles, bump
DATA_VERSION in web/src/App.jsx if any covered file's bytes changed and run:

    python scripts/record_web_data.py

The script uses the standard library only. It checks the committed version
and local git history, hashes the current data files, then replaces only
summary.json, atomically. It refuses to record changed CPS unit bundles
or reference data, which only the all-artifacts builder can verify. That
builder uses the same record writer and checks on its staged data before
installing anything.

The legacy summary has no record. Its exact shipped file hashes are pinned
here so CI can reject even a partly installed bundle or a gzip header change.
The summary's digest covers its canonical JSON excluding the record.
Microcosm bundles are currently optional: the browser handles a missing
file and the record explicitly lists its hash as null. Adding or removing
one counts as a change.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Dict, List, Mapping, Optional, Sequence

REPO = Path(__file__).resolve().parent.parent
WEB_DATA_DIR = REPO / "web" / "public" / "data"
APP_JSX = REPO / "web" / "src" / "App.jsx"
WEB_DATA_KEY = "web_data_files"
RECORD_COMMAND = "python scripts/record_web_data.py"

# App.jsx fetches these years. Keep them in step with its versioned URLs.
CPS_YEARS = tuple(range(2018, 2026))
MICROCOSM_YEARS = (2024, 2025)
DATA_VERSION_LINE = re.compile(
    r'^const DATA_VERSION = "([^"\n]*)";$', re.MULTILINE
)
DATA_VERSION_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# Older commits declared DATA_VERSION inside a function, indented.
DATA_VERSION_DIFF_LINE = re.compile(
    r'^[+-]\s*const DATA_VERSION = "([^"\n]+)";\s*$'
)

# Exact shipped bytes at main 4ce23b9, before summary.json held a record.
# PolicyEngine/povcalc#6 changed reference.json there and moved its URL
# to ?v=<DATA_VERSION>-pe-parameters, so DATA_VERSION itself stayed v4.
# For summary.json, hash canonical content instead of file formatting.
LEGACY_WEB_DATA = {
    "data_version": "2026-12-09-v4",
    "sha256": {
        "units_2018.json.gz": "03d67afa2fb80e9d071e097ead8901a9cad248434affd277bce3d56db0914743",
        "units_2019.json.gz": "d2a98bdbfe72cce99080a4c3acc8794990ca099bd964727bad74c580bf2899e4",
        "units_2020.json.gz": "8d8bb78e4f93e5565c730905af0d2f58b5cb86f2b6d430344a95b97fb97797b8",
        "units_2021.json.gz": "20072932d027344553ac10d5fdd1de43e08bf62d332ffdaede5107784c20fdac",
        "units_2022.json.gz": "c7ddf209f6895f2c88a0638d49399c7c240748da1efcf54a9d8571599b0c9a2d",
        "units_2023.json.gz": "bbbef6976edb5f991c3b09af5ec2b622a77691b8c443eb111002a3cdc3e4892e",
        "units_2024.json.gz": "79966c251318d9110928c718e2a87487c814058bc7e04d38d3fc4aca90205b52",
        "units_2025.json.gz": "2bbbc87e61fc786e4307d5acb227a07c42863c6855483025d60f51ae2fa419aa",
        "units_microcosm_2024.json.gz": None,
        "units_microcosm_2025.json.gz": None,
        "reference.json": "1560e3cbbe197177b18ecbd08215f326a1f30c51a76559347285d6022a8b89a7",
        "admin_benchmarks_2024.json": "c754ca12229b2ce5b24f7430dcf9b2a5f6aa6cc4f0a4cf6f85493c65c36a0f4c",
        "summary.json": "1b5d4304d4f3355049c334c60c69da847b992544bacc1c9a21cf6ab2b150885a",
    },
}


def file_sha256(path: Path) -> str:
    """Hash a covered file without loading it into memory."""
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def summary_sha256(summary: Mapping) -> str:
    """Hash canonical JSON content, leaving out the record itself."""
    # Normalize JSON object keys before sorting. The builder can supply
    # numeric keys; JSON serialization turns them into strings.
    content = json.loads(
        json.dumps({k: v for k, v in summary.items() if k != WEB_DATA_KEY})
    )
    digest = hashlib.sha256()
    encoder = json.JSONEncoder(sort_keys=True, separators=(",", ":"))
    for chunk in encoder.iterencode(content):
        digest.update(chunk.encode("utf-8"))
    return digest.hexdigest()


def validate_data_version(version: str) -> str:
    """Reject strings that change the URL without changing its query value."""
    if not isinstance(version, str) or not DATA_VERSION_TOKEN.fullmatch(
        version
    ):
        raise ValueError(
            f"DATA_VERSION must be a URL-safe token matching "
            f"^[A-Za-z0-9][A-Za-z0-9._-]*$; got {version!r}"
        )
    return version


def read_data_version(text: Optional[str] = None) -> str:
    """Read DATA_VERSION from web/src/App.jsx (or from its text)."""
    if text is None:
        text = APP_JSX.read_text(encoding="utf-8")
    found = DATA_VERSION_LINE.findall(text)
    if len(found) != 1:
        raise ValueError(
            f"App.jsx must hold one DATA_VERSION line; found {len(found)}"
        )
    return validate_data_version(found[0])


def web_data_names(years: Sequence[int] = CPS_YEARS) -> List[str]:
    """List every file fetched with DATA_VERSION, besides summary itself."""
    return (
        [f"units_{ry}.json.gz" for ry in years]
        + [f"units_microcosm_{ry}.json.gz" for ry in MICROCOSM_YEARS]
        + ["reference.json", "admin_benchmarks_2024.json"]
    )


def optional_web_data(name: str) -> bool:
    return name.startswith("units_microcosm_")


def changed_files(new: Mapping, old: Mapping) -> List[str]:
    """List added, changed and removed hash entries."""
    return sorted(
        name
        for name in new.keys() | old.keys()
        if name not in new or name not in old or new[name] != old[name]
    )


def run_git(*args: str) -> subprocess.CompletedProcess:
    """Run a read-only git command in this checkout; output as bytes."""
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True)


def git_head_bytes(rel: str) -> Optional[bytes]:
    """The bytes of ``rel`` (relative to the checkout) at git HEAD.

    None when HEAD has no such file; stops when git cannot read HEAD.
    """
    if run_git("rev-parse", "--verify", "-q", "HEAD").returncode:
        raise SystemExit(
            f"git cannot read HEAD in {REPO}, so the committed DATA_VERSION "
            "and web data are unknown"
        )
    if run_git("cat-file", "-e", f"HEAD:{rel}").returncode:
        return None
    done = run_git("cat-file", "blob", f"HEAD:{rel}")
    if done.returncode:
        raise SystemExit(f"git cannot read HEAD:{rel}")
    return done.stdout


def git_head_sha256(rel: str) -> Optional[str]:
    """Hash a committed blob exactly, without keeping its bytes in memory."""
    if run_git("cat-file", "-e", f"HEAD:{rel}").returncode:
        return None
    with subprocess.Popen(
        ["git", "-C", str(REPO), "cat-file", "blob", f"HEAD:{rel}"],
        stdout=subprocess.PIPE,
    ) as proc:
        digest = hashlib.file_digest(proc.stdout, "sha256").hexdigest()
        if proc.wait():
            raise SystemExit(f"git cannot read HEAD:{rel}")
    return digest


def committed_web_data(
    names: Sequence[str],
    read_committed: Callable[[str], Optional[bytes]] = git_head_bytes,
) -> Optional[dict]:
    """Read the committed summary record, or hash the exact legacy bytes.

    Before its first record, summary.json describes the legacy files.
    Compare their raw bytes, even gzip headers, under the committed
    App.jsx version. A Microcosm file may be absent; record null for it.
    """
    rel = WEB_DATA_DIR.relative_to(REPO).as_posix()
    summary_bytes = read_committed(f"{rel}/summary.json")
    summary = None
    if summary_bytes is not None:
        summary = json.loads(summary_bytes)
        record = summary.get(WEB_DATA_KEY)
        if record is not None:
            return record
    app = read_committed(APP_JSX.relative_to(REPO).as_posix())
    if app is None:
        return None
    digests = {}
    for name in names:
        path = f"{rel}/{name}"
        if read_committed is git_head_bytes:
            digest = git_head_sha256(path)
        else:
            data = read_committed(path)
            digest = None if data is None else hashlib.sha256(data).hexdigest()
        if digest is not None or optional_web_data(name):
            digests[name] = digest
    if summary is not None:
        digests["summary.json"] = summary_sha256(summary)
    return {
        "data_version": read_data_version(app.decode("utf-8")),
        "sha256": digests,
    }


class BaseWebDataUnavailable(ValueError):
    """Git cannot read the base branch's web data metadata."""


def comparison_web_data(
    summary: Mapping,
    data_version: str,
) -> dict:
    """Read the candidate's hashes for comparison against the base branch.

    Hash the candidate's files when the summary has no record. Check an
    existing candidate record against its files with check_web_data_record.
    """
    if WEB_DATA_KEY not in summary:
        hashes = web_data_record(
            WEB_DATA_DIR, data_version, summary=summary
        )["sha256"]
    else:
        recorded = summary[WEB_DATA_KEY]
        if (
            not isinstance(recorded, Mapping)
            or not isinstance(recorded.get("sha256"), Mapping)
            or recorded["sha256"].get("summary.json")
            != summary_sha256(summary)
            or recorded.get("data_version") != data_version
        ):
            raise ValueError(
                f"Invalid summary.json {WEB_DATA_KEY}. Run {RECORD_COMMAND}."
            )
        hashes = recorded["sha256"]
    return {
        "data_version": validate_data_version(data_version),
        "sha256": hashes,
    }


def base_web_data(
    base_ref: str,
    *,
    repo: Path = REPO,
) -> dict:
    """Read the base's record or hash its covered files from git."""

    def read(rel: str, *git_args: str) -> bytes:
        ref_path = f"{base_ref}:{rel}"
        try:
            done = subprocess.run(
                ["git", "-C", str(repo), *git_args, ref_path],
                capture_output=True,
            )
        except OSError as err:
            raise BaseWebDataUnavailable(
                f"Cannot read {ref_path}: {err}"
            ) from err
        if done.returncode:
            raise BaseWebDataUnavailable(
                f"Cannot read {ref_path}. Fetch the base branch and retry."
            )
        return done.stdout

    def hash_blob(rel: str) -> str:
        ref_path = f"{base_ref}:{rel}"
        try:
            with subprocess.Popen(
                ["git", "-C", str(repo), "show", ref_path],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            ) as proc:
                digest = hashlib.file_digest(proc.stdout, "sha256")
                if proc.wait():
                    raise BaseWebDataUnavailable(f"Cannot read {ref_path}.")
        except OSError as err:
            raise BaseWebDataUnavailable(
                f"Cannot read {ref_path}: {err}"
            ) from err
        return digest.hexdigest()

    data_dir = "web/public/data"
    summary = json.loads(read(f"{data_dir}/summary.json", "show"))
    version = read_data_version(
        read("web/src/App.jsx", "show").decode("utf-8")
    )
    if WEB_DATA_KEY in summary:
        return comparison_web_data(summary, version)

    present = set(read(data_dir, "ls-tree", "--name-only", "-z").split(b"\0"))
    hashes = {"summary.json": summary_sha256(summary)}
    for name in web_data_names():
        if name.encode("utf-8") in present:
            hashes[name] = hash_blob(f"{data_dir}/{name}")
        elif optional_web_data(name):
            hashes[name] = None
    return {"data_version": version, "sha256": hashes}


def data_versions_in_log(text: str) -> Dict[str, List[str]]:
    """Each DATA_VERSION in ``git log -p`` output, with its commits.

    ``text`` comes from ``git_data_version_history``'s command: a
    ``commit <id>`` line per commit, then its App.jsx diff. A version
    counts when a commit adds or removes its line.
    """
    used: Dict[str, List[str]] = {}
    commit = "unknown commit"
    for line in text.splitlines():
        if line.startswith("commit "):
            commit = line.split()[1][:12]
            continue
        found = DATA_VERSION_DIFF_LINE.match(line)
        if found:
            commits = used.setdefault(found.group(1), [])
            if commit not in commits:
                commits.append(commit)
    return used


def git_data_version_history() -> Dict[str, List[str]]:
    """Every DATA_VERSION web/src/App.jsx has held on a local ref.

    Reads ``git log -p`` of App.jsx over every local branch,
    remote-tracking branch and tag, and HEAD (merges against each parent),
    without the network: fetch first so origin's branches are current.
    Stops in a shallow checkout, whose history is incomplete, and when git
    cannot read the history.
    """
    shallow = run_git("rev-parse", "--is-shallow-repository")
    if shallow.returncode or shallow.stdout.strip() != b"false":
        raise SystemExit(
            f"{REPO} is a shallow checkout (or git cannot tell), so the "
            "DATA_VERSION history is incomplete; fetch the full history "
            "and rerun"
        )
    done = run_git(
        "log",
        "--branches",
        "--remotes",
        "--tags",
        "HEAD",
        "-m",
        "-p",
        "-U0",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--format=commit %H",
        '-Gconst DATA_VERSION = "',
        "--",
        APP_JSX.relative_to(REPO).as_posix(),
    )
    if done.returncode:
        raise SystemExit(
            "git cannot read the DATA_VERSION history of "
            f"{APP_JSX.relative_to(REPO).as_posix()}"
        )
    return data_versions_in_log(done.stdout.decode("utf-8", "replace"))


def require_new_data_version(
    version: str,
    committed: Optional[Mapping],
    history: Optional[Mapping[str, Sequence[str]]],
) -> None:
    """Stop when a DATA_VERSION other than the committed one is not new.

    ``committed`` is the committed tree's record (``committed_web_data``)
    and ``history`` maps each DATA_VERSION App.jsx has held on a local ref
    to its commits (``git_data_version_history``). Under the committed
    DATA_VERSION the files are compared by bytes
    (``require_data_version_bump``). Any other DATA_VERSION names new
    files, so it must never have named others: another branch, or a
    release later reverted, may already have used it, and browsers may
    still hold those files under it.
    """
    validate_data_version(version)
    if committed is not None and version == committed.get("data_version"):
        return
    seen = (history or {}).get(version)
    if seen:
        raise SystemExit(
            f"DATA_VERSION {version!r} is not the committed one "
            f"({(committed or {}).get('data_version')!r}), but "
            f"web/src/App.jsx already held it at {list(seen)}, so browsers "
            "may hold other files under it. Choose a DATA_VERSION that no "
            "local branch, remote-tracking branch or tag has used (fetch "
            "first) and rerun."
        )


def require_data_version_bump(
    new: Mapping,
    committed: Optional[Mapping],
    history: Optional[Mapping[str, Sequence[str]]] = None,
) -> None:
    """Stop when web data changed but DATA_VERSION did not, or when a new
    DATA_VERSION was already used.

    ``new`` is this run's ``web_data_files`` record, ``committed`` the
    committed tree's (``committed_web_data``) and ``history`` the
    DATA_VERSIONs App.jsx has held (``require_new_data_version``). The
    browser fetches every file with ``?v=<DATA_VERSION>``, so if any file's
    SHA-256 differs from the committed one (or the committed tree lacks the
    file) under the same DATA_VERSION, a cached old file could sit beside
    the new summary.json.
    """
    require_new_data_version(new.get("data_version"), committed, history)
    if committed is None:
        return
    old = committed.get("sha256") or {}
    changed = changed_files(new.get("sha256") or {}, old)
    if changed and new.get("data_version") == committed.get("data_version"):
        raise SystemExit(
            f"{changed} differ from the committed files, but DATA_VERSION "
            f"is still {new.get('data_version')!r}. Bump DATA_VERSION in "
            "web/src/App.jsx and rerun, so browsers fetch the new files."
        )


def web_data_record(
    web_data_dir: Path,
    data_version: str,
    *,
    summary: Mapping,
    staged_files: Optional[Mapping[str, Path]] = None,
    staged_texts: Optional[Mapping[str, str]] = None,
    years: Sequence[int] = CPS_YEARS,
    allow_missing: bool = False,
) -> dict:
    """Hash installed files and the supplied summary's canonical content."""
    validate_data_version(data_version)
    staged_files = staged_files or {}
    staged_texts = staged_texts or {}
    digests = {}
    for name in web_data_names(years):
        if name in staged_texts:
            digest = hashlib.sha256(
                staged_texts[name].encode("utf-8")
            ).hexdigest()
        else:
            path = staged_files.get(name, Path(web_data_dir) / name)
            if path.is_file():
                digest = file_sha256(path)
            elif optional_web_data(name) or allow_missing:
                digest = None
            else:
                raise ValueError(
                    f"Missing web data file {name}. Run {RECORD_COMMAND}."
                )
        digests[name] = digest
    digests["summary.json"] = summary_sha256(summary)
    return {
        "data_version": data_version,
        "data_version_source": APP_JSX.relative_to(REPO).as_posix(),
        "sha256": digests,
    }


def require_legacy_version_bump(
    record: Mapping, legacy: Mapping = LEGACY_WEB_DATA
) -> None:
    """A new record cannot describe nonlegacy bytes under the legacy version."""
    changed = changed_files(record["sha256"], legacy["sha256"])
    if changed and record["data_version"] == legacy["data_version"]:
        raise ValueError(
            f"{changed} differ from the pinned legacy web data files. "
            f"Bump DATA_VERSION in web/src/App.jsx and run {RECORD_COMMAND}."
        )


def check_web_data_record(
    summary: Mapping,
    web_data_dir: Path,
    data_version: str,
    *,
    years: Sequence[int] = CPS_YEARS,
    legacy: Mapping = LEGACY_WEB_DATA,
) -> None:
    """Check actual web data bytes against the summary record or legacy pin."""
    actual = web_data_record(
        web_data_dir, data_version, summary=summary, years=years
    )
    if WEB_DATA_KEY not in summary:
        changed = changed_files(actual["sha256"], legacy["sha256"])
        if changed:
            raise ValueError(
                f"{changed} differ from the pinned legacy web data files "
                f"but summary.json lacks {WEB_DATA_KEY}. Bump DATA_VERSION "
                f"and run {RECORD_COMMAND}."
            )
        return
    recorded = summary[WEB_DATA_KEY]
    if not isinstance(recorded, Mapping) or not isinstance(
        recorded.get("sha256"), Mapping
    ):
        raise ValueError(
            f"summary.json has an invalid {WEB_DATA_KEY}. Run {RECORD_COMMAND}."
        )
    changed = changed_files(actual["sha256"], recorded["sha256"])
    if changed:
        raise ValueError(
            f"{changed} do not match summary.json's {WEB_DATA_KEY}. "
            f"Run {RECORD_COMMAND}."
        )
    if recorded.get("data_version") != data_version:
        raise ValueError(
            f"summary.json's DATA_VERSION does not match web/src/App.jsx. "
            f"Run {RECORD_COMMAND}."
        )
    require_legacy_version_bump(actual, legacy)


def update_web_data_record(
    payload: Mapping,
    web_data_dir: Path,
    data_version: str,
    *,
    staged_files: Optional[Mapping[str, Path]] = None,
    staged_texts: Optional[Mapping[str, str]] = None,
    years: Sequence[int] = CPS_YEARS,
    committed: Optional[Mapping] = None,
    history: Optional[Mapping[str, Sequence[str]]] = None,
    check_data_version: bool = True,
) -> dict:
    """Return the payload with a new record after checking the version bump.

    The all-artifacts builder calls this with replacements staged off to the
    side. The standalone script calls it on installed files after another
    writer runs. Unpublished local builds may omit files they do not write
    and skip the publication-specific bump rules.
    """
    record = web_data_record(
        web_data_dir,
        data_version,
        summary=payload,
        staged_files=staged_files,
        staged_texts=staged_texts,
        years=years,
        allow_missing=not check_data_version,
    )
    if check_data_version:
        require_data_version_bump(record, committed, history)
        require_legacy_version_bump(record)
    return {**payload, WEB_DATA_KEY: record}


def require_cps_summary_match(
    payload: Mapping, record: Mapping, legacy: Mapping = LEGACY_WEB_DATA
) -> None:
    """Refuse to record CPS data that the previous summary did not describe.

    The standalone recorder follows benchmark and Microcosm builds, which
    do not write CPS bundles or reference data. Only the all-artifacts
    builder can bind changed CPS data to a newly computed summary. An
    interrupted CPS install must not become publishable by recording its
    partial output later.
    """
    previous = payload.get(WEB_DATA_KEY, legacy)
    if not isinstance(previous, Mapping) or not isinstance(
        previous.get("sha256"), Mapping
    ):
        raise ValueError(
            "Cannot verify the CPS files against summary.json. "
            "Rerun python scripts/build_all_artifacts.py."
        )
    changed = [
        name
        for name in changed_files(record["sha256"], previous["sha256"])
        if name == "reference.json"
        or (name.startswith("units_") and not optional_web_data(name))
    ]
    if changed:
        raise ValueError(
            f"{changed} differ from the CPS files described by summary.json. "
            "Rerun python scripts/build_all_artifacts.py rather than "
            "recording a possibly incomplete CPS build."
        )


def main() -> None:
    """Update summary.json without changing any other file."""
    summary = WEB_DATA_DIR / "summary.json"
    payload = json.loads(summary.read_text(encoding="utf-8"))
    result = update_web_data_record(
        payload,
        WEB_DATA_DIR,
        read_data_version(),
        committed=committed_web_data(web_data_names()),
        history=git_data_version_history(),
    )
    require_cps_summary_match(payload, result[WEB_DATA_KEY])
    serialized = json.dumps(result, separators=(",", ":"))
    temp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=summary.parent, delete=False
        ) as f:
            temp = Path(f.name)
            f.write(serialized)
        os.replace(temp, summary)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    print(f"Recorded web data files in {summary}.")


if __name__ == "__main__":
    main()

import hashlib
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from psd_scraper.cli import main
from psd_scraper.sources.cache import DiskCache
from psd_scraper.sources.http import HttpClient

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "dex"
LAST_MODIFIED = "Wed, 30 Dec 2026 12:00:00 GMT"
DATASET_NAMES = [
    "pokedex",
    "moves",
    "learnsets",
    "items",
    "abilities",
    "typechart",
    "aliases",
    "tiers",
    "champions",
]


def line_for(lines: list[str], dataset: str) -> str:
    for line in lines:
        if line.split()[0] == dataset:
            return line
    raise AssertionError(f"no output line for {dataset}")


class FixtureServer:
    """Serves tests/fixtures/dex/ with ETags and 304 support; `statuses` forces errors."""

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        for path in FIXTURES.iterdir():
            self.files[path.name] = path.read_bytes()
        self.statuses: dict[str, int] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        if name in self.statuses:
            return httpx.Response(self.statuses[name])
        if name not in self.files:
            return httpx.Response(404)
        etag = '"' + hashlib.sha256(self.files[name]).hexdigest()[:16] + '"'
        if request.headers.get("If-None-Match") == etag:
            return httpx.Response(304, headers={"ETag": etag})
        headers = {"ETag": etag, "Last-Modified": LAST_MODIFIED}
        return httpx.Response(200, content=self.files[name], headers=headers)

    def change_garchomp_gen9_tier(self, new_tier: str) -> None:
        text = self.files["teambuilder-tables.js"].decode("utf-8")
        start = text.index('"overrideTier":{"garchomp":"') + len('"overrideTier":{"garchomp":"')
        end = text.index('"', start)
        text = text[:start] + new_tier + text[end:]
        self.files["teambuilder-tables.js"] = text.encode("utf-8")


def factory_for(server: FixtureServer) -> Callable[[Path], HttpClient]:
    def make(cache_dir: Path) -> HttpClient:
        return HttpClient(
            transport=httpx.MockTransport(server),
            min_interval=0.0,
            max_attempts=1,
            cache=DiskCache(cache_dir),
        )

    return make


def run(
    args: list[str], server: FixtureServer, capsys: pytest.CaptureFixture[str]
) -> tuple[int, list[str]]:
    code = main(args, client_factory=factory_for(server))
    output = capsys.readouterr().out
    return code, output.strip().splitlines()


def test_dex_update_prints_per_dataset_lines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server = FixtureServer()
    code, lines = run(["dex", "update", "--data-dir", str(tmp_path)], server, capsys)
    assert code == 0
    assert len(lines) == len(DATASET_NAMES)
    for index, name in enumerate(DATASET_NAMES):
        assert lines[index].split()[0] == name
        assert "loaded" in lines[index]
    assert "loaded 7" in lines[0]
    assert "loaded 4" in lines[1]

    code, lines = run(["dex", "update", "--data-dir", str(tmp_path)], server, capsys)
    assert code == 0
    for line in lines:
        assert "unchanged" in line


def test_dex_update_prints_tier_change_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server = FixtureServer()
    run(["dex", "update", "--data-dir", str(tmp_path)], server, capsys)
    server.change_garchomp_gen9_tier("OU")
    code, lines = run(["dex", "update", "--data-dir", str(tmp_path)], server, capsys)
    assert code == 0
    tiers_line = line_for(lines, "tiers")
    assert tiers_line.startswith("tiers")
    assert "1 tier changes" in tiers_line

    code, lines = run(["dex", "update", "--data-dir", str(tmp_path)], server, capsys)
    assert "unchanged" in line_for(lines, "tiers")
    assert "0 tier changes" in line_for(lines, "tiers")


def test_dex_update_prints_champions_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server = FixtureServer()
    code, lines = run(["dex", "update", "--data-dir", str(tmp_path)], server, capsys)
    assert code == 0
    assert line_for(lines, "champions") == "champions  loaded 50 learnset rows, 12 overrides"

    code, lines = run(["dex", "update", "--data-dir", str(tmp_path)], server, capsys)
    assert line_for(lines, "champions") == "champions  unchanged"

    text = server.files["teambuilder-tables.js"].decode("utf-8")
    section = text.index('"natdexchampions":{')
    key = text.index('"learnsets":', section)
    text = text[:key] + '"learnsetz":' + text[key + len('"learnsets":') :]
    server.files["teambuilder-tables.js"] = text.encode("utf-8")
    code, lines = run(["dex", "update", "--data-dir", str(tmp_path)], server, capsys)
    assert code == 0
    assert line_for(lines, "champions") == "champions  loaded 25 learnset rows, 12 overrides"
    warnings = []
    for line in lines:
        if line.strip().startswith("warning:"):
            warnings.append(line.strip())
    assert len(warnings) == 1
    assert warnings[0].startswith("warning: champions natdexchampions.learnsets skipped:")


def test_only_flag_accepts_champions(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    server = FixtureServer()
    args = ["dex", "update", "--data-dir", str(tmp_path), "--only", "champions"]
    code, lines = run(args, server, capsys)
    assert code == 0
    assert len(lines) == 1
    assert lines[0].startswith("champions")
    cached = []
    for path in (tmp_path / "cache").rglob("*.body"):
        cached.append(path.name)
    assert cached == ["teambuilder-tables.js.body"]


def test_exit_code_1_on_failure(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    server = FixtureServer()
    server.statuses["items.js"] = 500
    code, lines = run(["dex", "update", "--data-dir", str(tmp_path)], server, capsys)
    assert code == 1
    failed = []
    for line in lines:
        if "FAILED" in line:
            failed.append(line)
    assert len(failed) == 1
    assert failed[0].startswith("items")
    assert "500" in failed[0]


def test_only_flag_validates_names(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    server = FixtureServer()
    args = ["dex", "update", "--data-dir", str(tmp_path), "--only", "moves,tiers"]
    code, lines = run(args, server, capsys)
    assert code == 0
    assert len(lines) == 2
    assert lines[0].startswith("moves")
    assert lines[1].startswith("tiers")

    with pytest.raises(SystemExit) as caught:
        main(["dex", "update", "--data-dir", str(tmp_path), "--only", "moves,bogus"])
    assert caught.value.code == 2
    assert "bogus" in capsys.readouterr().err


def test_data_dir_flag(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    server = FixtureServer()
    data_dir = tmp_path / "somewhere" / "data"
    run(["dex", "update", "--data-dir", str(data_dir), "--only", "moves"], server, capsys)
    assert (data_dir / "psd.db").is_file()
    cached = []
    for path in (data_dir / "cache").rglob("*.body"):
        cached.append(path.name)
    assert cached == ["moves.json.body"]


def test_tier_changes_lists_rows(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    server = FixtureServer()
    base = ["--data-dir", str(tmp_path)]
    run(["dex", "update", *base], server, capsys)
    code, lines = run(["dex", "tier-changes", *base], server, capsys)
    assert code == 0
    # The first load is a baseline, not a change, so nothing is listed yet.
    assert lines == ["No tier changes recorded."]

    server.change_garchomp_gen9_tier("OU")
    run(["dex", "update", *base], server, capsys)
    code, lines = run(["dex", "tier-changes", *base], server, capsys)
    assert len(lines) == 1
    assert "gen9" in lines[0]
    assert "garchomp" in lines[0]
    assert "UUBL -> OU" in lines[0]

    code, lines = run(["dex", "tier-changes", "--all", *base], server, capsys)
    assert len(lines) > 50


def test_tier_changes_since_and_section_filters(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server = FixtureServer()
    base = ["--data-dir", str(tmp_path)]
    run(["dex", "update", *base], server, capsys)
    server.change_garchomp_gen9_tier("OU")
    run(["dex", "update", *base], server, capsys)

    code, lines = run(["dex", "tier-changes", "--section", "gen9", *base], server, capsys)
    assert len(lines) == 1
    code, lines = run(["dex", "tier-changes", "--section", "champions", *base], server, capsys)
    assert lines == ["No tier changes recorded."]
    code, lines = run(["dex", "tier-changes", "--since", "2999-01-01", *base], server, capsys)
    assert lines == ["No tier changes recorded."]
    code, lines = run(["dex", "tier-changes", "--since", "2000-01-01", *base], server, capsys)
    assert len(lines) == 1

    with pytest.raises(SystemExit) as caught:
        main(["dex", "tier-changes", "--since", "yesterday", *base])
    assert caught.value.code == 2

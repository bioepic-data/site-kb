"""Curation history: vendored schema, scaffolding, validation, and advisory coverage."""
import hashlib
from pathlib import Path
import subprocess

import pytest
from typer.testing import CliRunner
import yaml

from site_kb.scripts import history

ROOT = Path(__file__).parents[1]
runner = CliRunner()


def scaffold(directory, *extra, path="db/curated/sites/ngee_arctic.yaml", details="Read the source page."):
    return runner.invoke(history.app, [
        "new", "--path", path, "--event", "EDIT", "--outcome", "changed", "--summary", "Test",
        "--history-dir", str(directory), "--timestamp", "2026-01-02T03:04:05",
        *(["--details", details] if details else []), *extra])


def test_schema_is_the_mechmaker_canon():
    # The hash mechmaker pins for every Mech. Change it only with a new upstream copy.
    assert hashlib.md5(history.SCHEMA.read_bytes()).hexdigest() == "3742bc2068b637868c48aba406f6569d"


def test_committed_history_is_valid():
    result = runner.invoke(history.app, ["validate", str(ROOT / "history")])
    assert result.exit_code == 0, result.output
    assert "Checked 0 " not in result.output


@pytest.mark.parametrize("path, expected", [
    ("db/curated/overrides/deims_neon_geometry.yaml", ("record", "overrides_deims_neon_geometry")),
    ("db/curated/variables/mixs.yaml", ("record", "variables_mixs")),
    ("db/curated/variable_mappings/bervo.yaml", ("mapping", "variable_mappings_bervo")),
    ("db/curated/classification_mappings/neon.yaml", ("mapping", "classification_mappings_neon")),
    ("db/profiles/wastewater_sludge.yaml", ("record", "profiles_wastewater_sludge")),
    ("src/site_kb/schema/site_kb.yaml", ("schema", "site_kb")),
])
def test_targets(path, expected):
    assert history.target_for(path) == (*expected, path)


@pytest.mark.parametrize("path", [
    "db/curated/variable_mappings/README.md", "db/raw/neon/sites.json.gz", "src/site_kb/schema/history.yaml"])
def test_files_that_need_no_history(path):
    assert history.target_for(path) is None


def test_new_writes_once_and_validates(tmp_path):
    assert scaffold(tmp_path).exit_code == 0
    assert not list(tmp_path.rglob("*.yaml"))  # Dry run by default.

    result = scaffold(tmp_path, "--apply", "--pr", "5", "--model", "claude-opus-5-6")
    assert result.exit_code == 0, result.output
    [path] = tmp_path.rglob("*.yaml")
    assert path.parent == tmp_path / "records" / "ngee_arctic"
    assert path.stem.startswith("2026-01-02T030405Z-claude-code-")
    record = yaml.safe_load(path.read_text())
    assert record["session"]["timestamp"] == "2026-01-02T03:04:05Z"
    assert record["links"] == {"prs": [f"{history.REPO_URL}/pull/5"]}
    assert runner.invoke(history.app, ["validate", str(tmp_path)]).exit_code == 0
    assert isinstance(scaffold(tmp_path, "--apply").exception, FileExistsError)


@pytest.mark.parametrize("arguments", [{"details": None}, {"path": "README.md"}])
def test_new_rejects_incomplete_records(tmp_path, arguments):
    assert scaffold(tmp_path, "--apply", **arguments).exit_code != 0
    assert not list(tmp_path.rglob("*.yaml"))


@pytest.mark.parametrize("change", [
    lambda record: record["events"][0].update(details=history.PLACEHOLDER),
    lambda record: record["events"][0].update(outcome="done"),
    lambda record: record.update(extra="unknown field"),
    lambda record: record["session"].update(id="another-session"),
    lambda record: record["target"].update(slug="ngee_tropics"),
])
def test_validate_rejects(tmp_path, change):
    scaffold(tmp_path, "--apply")
    [path] = tmp_path.rglob("*.yaml")
    record = yaml.safe_load(path.read_text())
    change(record)
    path.write_text(yaml.safe_dump(record))
    result = runner.invoke(history.app, ["validate", str(tmp_path)])
    assert result.exit_code == 1, result.output


def test_coverage_warns_without_failing(tmp_path, monkeypatch):
    def git(*arguments):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *arguments],
                       cwd=tmp_path, check=True, capture_output=True)

    def commit(*paths):
        for path in paths:
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / path).write_text("changed")
        git("add", ".")
        git("commit", "-m", "change")

    git("init", "-b", "main")
    commit("README.md")
    git("switch", "-c", "work")
    commit("db/imported/deims/a.yaml", "db/imported/deims/bälgsjön.yaml", "db/curated/sites/covered.yaml",
           "history/records/covered/one.yaml")
    monkeypatch.chdir(tmp_path)
    assert history.uncovered("main") == [("db/imported/deims", "history/records/imported_deims")]
    result = runner.invoke(history.app, ["coverage", "--base", "main"])
    assert result.exit_code == 0
    assert "::warning file=db/imported/deims::" in result.output

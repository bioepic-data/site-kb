"""Curated relations and mappings carry quotes that really occur in their cached sources."""
from copy import deepcopy
from pathlib import Path

import pytest
import requests
import yaml
from typer.testing import CliRunner

from site_kb.scripts.check_evidence import TARGETS, app, check_file, claims, make_plugin
from site_kb.scripts.evidence import reference_url

ROOT = Path(__file__).parents[1]
RELATIONS = ROOT / "db/curated/harmonization/lter_ngee.yaml"
TARGET = "SiteHarmonizationCollection"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("Quote checking unexpectedly accessed the network")
    monkeypatch.setattr(requests.sessions.Session, "request", refuse)


@pytest.fixture(scope="module")
def plugin():
    return make_plugin()


@pytest.fixture
def relation():
    return deepcopy(yaml.safe_load(RELATIONS.read_text())["relations"][0])


def check(relation, plugin, tmp_path):
    path = tmp_path / "relations.yaml"
    path.write_text(yaml.safe_dump({"relations": [relation]}))
    return check_file(path, TARGET, plugin)


def test_all_curated_quotes_are_checked_offline():
    result = CliRunner().invoke(app, [])
    assert result.exit_code == 0, result.output
    assert "harmonization/lter_ngee.yaml: 28 quotes checked; 12 relations" in result.output  # Not a vacuous pass.


def test_every_claim_file_has_quotes(plugin):
    for directory in ("harmonization", "variable_mappings", "classification_mappings"):
        for path in (ROOT / "db/curated" / directory).glob("*.yaml"):
            errors, counts = check_file(path, TARGETS[directory], plugin)
            snippets = sum("snippet" in e for _, c in claims(yaml.safe_load(path.read_text())) for e in c["evidence"])
            assert not errors and counts["quotes"] == snippets >= counts["claims"] > 0


def test_altered_quote_fails(relation, plugin, tmp_path):
    assert check(relation, plugin, tmp_path)[0] == []
    relation["evidence"][0]["snippet"] = "The Harvard Forest tower is on land owned by Yale University."
    errors, counts = check(relation, plugin, tmp_path)
    assert len(errors) == 1 and "not found" in errors[0] and counts["quotes"] == len(relation["evidence"])


def test_altered_quote_fails_the_command(relation, tmp_path):
    relation["evidence"][0]["snippet"] = "The Harvard Forest tower is on land owned by Yale University."
    (tmp_path / "harmonization").mkdir()
    (tmp_path / "harmonization/x.yaml").write_text(yaml.safe_dump({"relations": [relation]}))
    result = CliRunner().invoke(app, ["--curated-dir", str(tmp_path)])
    assert result.exit_code == 1 and "ERROR harmonization/x.yaml" in result.output


@pytest.mark.parametrize("edit,message", [
    ({"snippet": None}, "neither a snippet nor a full_text_request"),
    ({"reference": "url:https://example.org/never-fetched"}, "is not cached"),
    ({"reference": "file:db/raw/deims/missing.json"}, "is not cached"),
    ({"reference_title": "Invented title"}, "not the cached title"),
    ({"supports": "NO_EVIDENCE"}, "no supporting quote"),
])
def test_incomplete_evidence_is_rejected(relation, plugin, tmp_path, edit, message):
    relation["evidence"] = [{**relation["evidence"][0], **edit}]
    assert any(message in e for e in check(relation, plugin, tmp_path)[0])


def test_a_request_marks_a_claim_as_open(relation, plugin, tmp_path):
    item = relation["evidence"][0]
    item.pop("snippet")
    relation["evidence"] = [{**item, "supports": "NO_EVIDENCE", "full_text_request": {"reason": "FIND_SUPPORT"}}]
    errors, counts = check(relation, plugin, tmp_path)
    assert not errors and counts["open"] == 1


def test_every_curated_reference_has_a_reader_link():
    for directory in ("harmonization", "variable_mappings", "classification_mappings"):
        for path in (ROOT / "db/curated" / directory).glob("*.yaml"):
            for _, claim in claims(yaml.safe_load(path.read_text())):
                assert all(reference_url(e["reference"]).startswith("http") for e in claim["evidence"])

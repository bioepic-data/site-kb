"""Finding, scoring and publishing links between sites and BioProjects, without the network."""
from copy import deepcopy
import csv
import doctest
import json
from pathlib import Path

import duckdb
import httpx
import pytest
import shapely
import yaml
from typer.testing import CliRunner

from site_kb.scripts import biosample_extract, biosample_links, biosample_overlap
from site_kb.scripts.biosample_links import app, classify, km_outside, quotes
from site_kb.scripts.build_db import check_sample_links
from site_kb.scripts.check_evidence import check_file, make_plugin

ROOT = Path(__file__).parents[1]
CURATED = ROOT / "db/curated/sample_links/neon_deims.yaml"
SITES = {"sites": [
    {"id": "site_kb:oakwood", "name": "Oakwood Forest - United States of America", "location": {
        "latitude": 40.0, "longitude": -90.0, "country": "United States", "state_province": "Illinois"},
     "network_registrations": [{"network": "DEIMS", "network_id": "x"}]},
    {"id": "site_kb:oakwood-neon", "name": "Oakwood Forest NEON", "location": {
        "latitude": 40.01, "longitude": -90.0, "country": "United States", "state_province": "Illinois"},
     "network_registrations": [{"network": "NEON", "network_id": "OAKW"}]},
    {"id": "site_kb:tower", "name": "Oakwood Forest tower", "location": {"latitude": 40.0, "longitude": -90.0},
     "network_registrations": [{"network": "AMERIFLUX", "network_id": "US-Oak"}]}]}
SAMPLE = {"biosample": None, "bioproject": "PRJNA1", "center_name": "LAB", "organism": "soil metagenome", "sample_name": "s",
          "geo_loc_name": "USA: Oakwood Forest, Illinois", "country": "USA", "collection_date": "2020-05-01", "place_text": "",
          "lat_lon": "40.00 N 90.00 W", "lat": 40.0, "lon": -90.0}
SAMPLES = [
    {"biosample": "SAMN1"},
    {"biosample": "SAMN2", "collection_date": "2021"},
    {"biosample": "SAMN3", "sample_name": "OAKW_001-M-2020", "bioproject": "PRJNA2"},
    {"biosample": "SAMN4", "geo_loc_name": "USA: Illinois", "bioproject": "PRJNA3"},
    {"biosample": "SAMN5", "geo_loc_name": "USA: Oakwood Forest, Oregon", "bioproject": "PRJNA4"},
    {"biosample": "SAMN6", "place_text": "greenhouse soil", "bioproject": "PRJNA5"},
    {"biosample": "SAMN7", "lat": None, "lon": None, "bioproject": "PRJNA6"},
    {"biosample": "SAMN8", "lat": 45.0, "bioproject": "PRJNA7"},
    # 40.00 N 89.58 W meaning 89 degrees 58 minutes, 3 km from the site.
    {"biosample": "SAMN9", "lon": -89.58, "bioproject": "PRJNA8"},
    {"biosample": "SAMN10", "bioproject": "PRJNA9"}, {"biosample": "SAMN11", "bioproject": "PRJNA10"}]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("Unexpected network access")
    monkeypatch.setattr(httpx.Client, "send", refuse)


@pytest.fixture
def staged(tmp_path):
    """Candidates proposed from a small mirror extract."""
    (tmp_path / "shards").mkdir()
    rows = [SAMPLE | sample for sample in SAMPLES]
    (tmp_path / "rows.json").write_text(json.dumps(rows))
    with duckdb.connect() as db:
        db.execute(f"copy (select * from read_json('{tmp_path}/rows.json')) to '{tmp_path}/shards/a.parquet'")
    (tmp_path / "sites.yaml").write_text(yaml.safe_dump(SITES))
    (tmp_path / "nmdc.txt").write_text("SAMN2\n")
    (tmp_path / "gold.tsv").write_text("biosample\tstudy\nSAMN10\tGs0000001\nSAMN11\tGs0000001\n")
    (tmp_path / "titles.json").write_text(json.dumps({r["bioproject"]: "Soil survey" for r in rows}))
    result = CliRunner().invoke(app, ["propose", "--database", f"{tmp_path}/sites.yaml", "--cache", str(tmp_path),
                                      "--output", f"{tmp_path}/staged"])
    assert result.exit_code == 0, result.output
    return tmp_path / "staged"


@pytest.fixture
def groups(staged):
    return {g["group"]: g for g in json.loads((staged / "candidates.json").read_text())["groups"]}


@pytest.mark.parametrize("module", [biosample_extract, biosample_links, biosample_overlap])
def test_doctests(module):
    results = doctest.testmod(module)
    assert results.attempted and not results.failed


def test_extract_reads_mirror_rows():
    with duckdb.connect() as db:
        db.execute("""create table mirror as select * from (values
            ('SAMN1', 'P', 'C', 'soil metagenome', 'n', ['USA: X'], 'USA', ['2020'],
             [{k: 'lat_lon_sam_s_dpl34', v: '40.5 N 90.25 W'}, {k: 'isolation_source_sam', v: 'Oakwood Forest'}]),
            ('SAMN2', 'P', 'C', 'soil metagenome', 'n', ['USA: X'], 'USA', ['2020'],
             [{k: 'geographic_location__latitude__sam', v: '-3.5'}, {k: 'geographic_location__longitude__sam', v: '12'}]),
            ('SAMN3', 'P', 'C', 'soil metagenome', 'n', ['USA: X'], 'USA', ['2020'], [{k: 'lat_lon_sam_s_dpl34', v: 'missing'}]),
            ('SAMN4', 'P', 'C', 'human gut metagenome', 'n', ['USA: X'], 'USA', ['2020'], [{k: 'lat_lon_sam_s_dpl34', v: '1 N 1 E'}])
            ) t(biosample, bioproject, center_name, organism, sample_name, geo_loc_name_sam, geo_loc_name_country_calc,
                collection_date_sam, attributes)""")
        rows = {r[0]: r[1:] for r in db.execute(
            f"select biosample, lat, lon, place_text from ({biosample_extract.extract_sql('mirror')})").fetchall()}
    assert rows == {"SAMN1": (40.5, -90.25, "Oakwood Forest"), "SAMN2": (-3.5, 12.0, ""), "SAMN3": (None, None, "")}


def test_location_and_name_make_a_link(groups):
    link = groups["PRJNA1"]
    assert (link["verdict"], link["site"], link["sample_count"], link["nmdc"]) == ("LINK", "site_kb:oakwood", 2, 1)
    assert (link["first_date"], link["last_date"]) == ("2020-05-01", "2021")


def test_neon_plot_codes_go_to_the_neon_site(groups):
    assert (groups["PRJNA2"]["verdict"], groups["PRJNA2"]["site"]) == ("LINK", "site_kb:oakwood-neon")


@pytest.mark.parametrize("project,verdict", [
    ("PRJNA3", "PLACE_ONLY"), ("PRJNA4", "OTHER_PLACE"), ("PRJNA5", "LAB_MATERIAL"),
    ("PRJNA6", "NAME_NO_POINT"), ("PRJNA7", "NAME_ELSEWHERE"), ("PRJNA8", "NAME_AS_MINUTES")])
def test_everything_else_is_held_with_a_reason(groups, project, verdict):
    assert groups[project]["verdict"] == verdict


def test_single_sample_projects_are_grouped_by_gold_study(groups):
    assert groups["Gs0000001"]["projects"] == ["PRJNA10", "PRJNA9"] and groups["Gs0000001"]["gold_study"] == "Gs0000001"


def test_sites_outside_the_chosen_networks_are_ignored(groups):
    assert "site_kb:tower" not in {g["site"] for g in groups.values()}


@pytest.mark.parametrize("lat,lon,verdict", [
    (40.12345, -90.00312, "LINK"),  # 80 m outside
    (40.12345, -89.99912, "OUTSIDE_BOUNDARY"),  # 415 m outside
    (40.12, -90.0, "LINK")])  # 340 m outside, within the rounding of two decimals
def test_boundary_allows_only_for_rounding(lat, lon, verdict):
    site = {"boundary": shapely.box(-91, 39, -90.004, 41), "broad": False, "aquatic": False, "code": None,
            "names": ["oakwood forest"], "country": "United States", "state": "Illinois"}
    assert km_outside(site["boundary"], lat, lon) > 0
    assert classify(site, SAMPLE | {"lat": lat, "lon": lon}, "", set())[0] == verdict


def write_labels(path, groups, label):
    with path.open("w") as handle:
        writer = csv.DictWriter(handle, biosample_links.LABEL_COLUMNS, delimiter="\t")
        writer.writeheader()
        writer.writerows({k: g.get(k, "") for k in biosample_links.LABEL_COLUMNS} | {"label": label} for g in groups)


def test_draw_excludes_labelled_groups(staged, groups, tmp_path):
    links = [g for g in groups.values() if g["verdict"] == "LINK"]
    write_labels(tmp_path / "old.tsv", links[:1], "yes")
    result = CliRunner().invoke(app, ["draw", f"{tmp_path}/new.tsv", "--staged", str(staged), "--exclude", f"{tmp_path}/old.tsv"])
    assert result.exit_code == 0, result.output
    drawn = [r for r in csv.DictReader((tmp_path / "new.tsv").open(), delimiter="\t") if r["verdict"] == "LINK"]
    assert {r["group"] for r in drawn} == {g["group"] for g in links[1:]}


def test_evaluate_reports_precision(staged, groups, tmp_path):
    write_labels(tmp_path / "labels.tsv", groups.values(), "yes")
    result = CliRunner().invoke(app, ["evaluate", f"{tmp_path}/labels.tsv", "--staged", str(staged)])
    assert "LINK: 3 yes, 0 no, 0 unclear of 3; 100.0% yes" in result.output and "Estimated recall: 33%" in result.output


def test_unread_links_need_measured_precision(staged, groups, tmp_path):
    write_labels(tmp_path / "labels.tsv", [g for g in groups.values() if g["verdict"] == "LINK"], "no")
    result = CliRunner().invoke(app, ["publish", f"{tmp_path}/labels.tsv", "--staged", str(staged), "--accept-unread",
                                      "--retrieved-on", "2026-12-26", "--output", f"{tmp_path}/out.yaml"])
    assert result.exit_code == 2 and not (tmp_path / "out.yaml").exists()


def test_quotes_fall_back_to_the_sample_name_and_split_coordinates():
    record = ('<Ids><Id db_label="Sample name">OAKW.2018.25</Id></Ids><Title>Soil</Title>'
              '<Attribute attribute_name="geographic location (latitude)">40.1</Attribute>'
              '<Attribute attribute_name="geographic location (longitude)">-90.2</Attribute>')
    assert quotes(record, {"names": ["oakwood forest"], "code": "OAKW"}, {"OAKW"}) == (
        'Sample name">OAKW.2018.25', 'geographic location (latitude)">40.1 ... geographic location (longitude)">-90.2')


@pytest.fixture(scope="module")
def plugin():
    return make_plugin()


@pytest.fixture(scope="module")
def curated():
    return yaml.safe_load(CURATED.read_text())


def check(link, plugin, tmp_path):
    path = tmp_path / "links.yaml"
    path.write_text(yaml.safe_dump({"source_url": "https://example.org", "retrieved_on": "2026-12-26", "sample_links": [link]}))
    return check_file(path, "SiteSampleLinkCollection", plugin)[0]


def test_every_curated_link_has_checked_quotes(curated, plugin):
    errors, counts = check_file(CURATED, "SiteSampleLinkCollection", plugin)
    assert not errors and counts["quotes"] == 2 * len(curated["sample_links"]) > 0


def test_altered_quote_is_rejected(curated, plugin, tmp_path):
    link = deepcopy(curated["sample_links"][0])
    assert check(link, plugin, tmp_path) == []
    link["evidence"][0]["snippet"] = "USA: Oregon, Penny Lane field site"
    assert len(check(link, plugin, tmp_path)) == 1


def test_another_samples_record_is_rejected(curated, plugin, tmp_path):
    link, other = deepcopy(curated["sample_links"][:2])
    link["evidence"] = other["evidence"]
    assert all("not the record of the linked sample" in e for e in check(link, plugin, tmp_path))


@pytest.mark.parametrize("change,message", [
    ({"site": "site_kb:nowhere"}, "unknown sites"), ({"bioprojects": ["PRJNA1", "PRJNA2"]}, "without a gold_study")])
def test_build_rejects_bad_links(tmp_path, change, message):
    link = {"site": "site_kb:oakwood", "bioprojects": ["PRJNA1"]}
    path = tmp_path / "links.yaml"
    path.write_text(yaml.safe_dump({"sample_links": [link]}))
    check_sample_links(tmp_path, {"site_kb:oakwood"})
    path.write_text(yaml.safe_dump({"sample_links": [link | change]}))
    with pytest.raises(ValueError, match=message):
        check_sample_links(tmp_path, {"site_kb:oakwood"})

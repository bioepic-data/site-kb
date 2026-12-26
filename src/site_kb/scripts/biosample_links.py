"""Propose links between sites and the NCBI BioProjects whose samples were taken there.

A sample supports a link when it lies inside the site's boundary (or within 5 km of its
point when it has none) and its text names the site. Everything else is held with a
reason. See docs/research/biosample-mining-strategy.md.
"""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
import datetime as dt
from functools import lru_cache
import html
import json
import math
import os
from pathlib import Path
import random
import re
import unicodedata

import duckdb
import httpx
import shapely
import typer
import yaml

from site_kb.scripts.biosample_extract import BUCKET
from site_kb.scripts.check_evidence import make_plugin

app = typer.Typer(help=__doc__)
CACHE = Path(".cache/biosample-links")
STAGED = Path("db/staged/biosample")
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
RADIUS_KM = 5
BOUNDARY_SLACK_KM = 0.1
LABEL_COLUMNS = ["verdict", "site", "site_name", "group", "example", "sample_count", "km", "in_box", "matched_name",
                 "geo_loc_name", "place_text", "sample_name", "organism", "title", "label", "reason"]
BROAD_KM2 = 2500
# Network labels and record boilerplate that submitters do not write.
BOILERPLATE = re.compile(
    r"\([^)]*\)|\b(?:NEON|LTER|LTSER|LTsER|MLTER|Mex-LTER|AusLTER|TERENO|TERN|OZCAR-RI|Zone Atelier|SuperSite|"
    r"Long[- ]Term Ecological Research|site cluster|IT\d+|SIC\d+)\b[ -]*", re.I)
STOPWORDS = {"the", "of", "de", "la", "le", "del", "di", "du", "des", "and", "at", "in"}
# Words that say what a place is, not which place it is.
GENERIC = set("""agricultural agroecosystem area basin bay catchment center centre coastal creek ecological ecosystem
    experimental experiment farm field forest grassland island lake laboratory lagoon main mountain national natural
    nature north northern observatory park plot plots region research reserve river sea site south southern station
    university urban upper lower valley watershed wetland biological long term monitoring""".split())
LAB = re.compile(r"\b(?:cultures?|cultured|co-?cultures?|enriche?d|enrichments?|greenhouse|growth chamber|bioreactors?|"
                 r"synthetic|mock|in vitro|mesocosms?|microcosms?|incubat\w+|common garden|"
                 r"wastewater|sewage|sludge|biosolids|ferment\w*|digestate)\b", re.I)
NEEDED_PRECISION = 0.95  # Before unread links may be accepted
MIN_QUOTE = 15  # min_excerpt_length in .linkml-reference-validator.yaml
LAND = re.compile(r"\b(?:soil|rhizosphere|root|phyllosphere|leaf|litter|plant|permafrost|tundra|insect|fungus|air)\b", re.I)
# A name ending in one of these is a whole region; without a boundary it does not single out a site.
REGION = {"island", "islands", "peninsula", "sea", "ocean", "province", "region", "county"}
WATER_BODIES = {"lake", "river", "stream"}
NEON_TEXT = re.compile(r"\bNEON\b|National Ecological Observatory Network")
COUNTRIES = {
    "united states of america": "usa", "united states": "usa", "czechia": "czech republic", "turkiye": "turkey",
    "korea": "south korea", "viet nam": "viet nam", "svalbard and jan mayen": "norway", "svalbard": "norway",
    "hong kong": "china", "russian federation": "russia", "puerto rico": "usa", "lao people s democratic republic": "laos"}
STATES = """Alabama Alaska Arizona Arkansas California Colorado Connecticut Delaware Florida Georgia Hawaii Idaho
    Illinois Indiana Iowa Kansas Kentucky Louisiana Maine Maryland Massachusetts Michigan Minnesota Mississippi
    Missouri Montana Nebraska Nevada New_Hampshire New_Jersey New_Mexico New_York North_Carolina North_Dakota Ohio
    Oklahoma Oregon Pennsylvania Rhode_Island South_Carolina South_Dakota Tennessee Texas Utah Vermont Virginia
    Washington West_Virginia Wisconsin Wyoming""".replace("_", " ")
STATES = re.findall(r"(?:New|North|South|West|Rhode) \w+|\w+", STATES)
KM = """if(p.lat is null or p.lon is null, null, 2 * 6371 * asin(sqrt(least(1, pow(sin(radians(p.lat - s.lat) / 2), 2)
    + cos(radians(s.lat)) * cos(radians(p.lat)) * pow(sin(radians(p.lon - s.lon) / 2), 2)))))"""


@lru_cache(maxsize=None)
def normalize(text: str) -> str:
    """Lower-case words without accents or punctuation, with initials joined.

    >>> normalize("H. J. Andrews Experimental Forest")
    'hj andrews experimental forest'
    >>> normalize("Utqiaġvik (Barrow)")
    'utqiagvik barrow'
    """
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    words = re.sub(r"[^a-z0-9]+", " ", ascii_text).strip()
    return re.sub(r"\b([a-z]) (?=[a-z]\b)", r"\1", words)


def match_names(names: list[str]) -> list[str]:
    """Normalized names distinctive enough to match in free text.

    A name needs two words that are not stopwords, one of which is not generic, so
    towns ("Davos") and descriptions ("Research Station") do not count.

    >>> match_names(["Harvard Forest & Quabbin Watershed NEON - United States of America"])
    ['harvard forest', 'harvard forest quabbin watershed', 'quabbin watershed']
    >>> match_names(["Davos - Switzerland", "TERENO - Bode catchment - Germany"])
    ['bode catchment']
    """
    found = set()
    for name in names:
        core = BOILERPLATE.sub(" ", re.sub(r" - [^-]+$", "", name))
        # After a comma comes a region ("Guanabara Bay, Rio de Janeiro"), not another name.
        for part in [core, *re.split(r" - |[/&:;]", core.split(",")[0])]:
            words = [w for w in normalize(part).split() if w not in STOPWORDS]
            if len(words) >= 2 and any(w not in GENERIC and not w.isdigit() for w in words):
                found.add(normalize(part))
    return sorted(found)


def neon_code(text: str, codes: set[str]) -> str | None:
    """A NEON site code in a form only NEON samples use: a plot name, or alone after the country.

    >>> neon_code("HARV_013-M-9", {"HARV"}), neon_code("USA:HARV", {"HARV"}), neon_code("HARV", {"HARV"})
    ('HARV', 'HARV', None)
    >>> neon_code("NEON77-PUUM-M1-2-T0", {"PUUM"})
    'PUUM'
    """
    for pattern in (r"\b([A-Z]{4})[_.]\d", r"\bUSA: ?([A-Z]{4})\b", r"\bNEON\d*\b.*?\b([A-Z]{4})\b"):
        for code in re.findall(pattern, text):
            if code in codes:
                return code
    return None


def names_site(site: dict, text: str) -> str | None:
    """The longest of the site's names in the text.

    >>> names_site({"names": ["harvard forest"]}, "USA: Harvard Forest, Petersham")
    'harvard forest'
    """
    padded = f" {normalize(text)} "
    return next((n for n in sorted(site["names"], key=len, reverse=True) if f" {n} " in padded), None)


def conflict(site: dict, country: str | None, geo_loc_name: str | None) -> bool:
    """Whether the sample's stated country or US state differs from the site's.

    >>> site = {"country": "United States", "state": "Wisconsin"}
    >>> conflict(site, "USA", "USA: Willow Creek, California"), conflict(site, "USA", "USA: Wisconsin")
    (True, False)
    """
    if site.get("country") and country and country != "uncalculated":
        parts = [normalize(p) for p in re.split(r",|\(", site["country"])]
        sample = normalize(country)
        if COUNTRIES.get(sample, sample) not in {COUNTRIES.get(p, p) for p in parts}:
            return True
    stated = [s for s in STATES if re.search(rf"\b{s}\b", geo_loc_name or "", re.I)]
    if "West Virginia" in stated:
        stated.remove("Virginia")
    return bool(stated and site.get("state") in STATES and site["state"] not in stated)


def box_km2(box: dict) -> float:
    """Approximate area of a bounding box.

    >>> round(box_km2({"west": 0, "east": 1, "south": 0, "north": 1}), -2)
    12400.0
    """
    width = math.cos(math.radians((box["north"] + box["south"]) / 2)) * (box["east"] - box["west"])
    return width * (box["north"] - box["south"]) * 111.2 ** 2


@lru_cache(maxsize=None)
def km_outside(boundary: shapely.Geometry, lat: float, lon: float) -> float:
    """Approximate distance from a point to a longitude/latitude boundary, or 0 if it is inside.

    >>> square = shapely.from_wkt("POLYGON ((0 0, 2 0, 2 2, 0 2, 0 0))")
    >>> km_outside(square, 1, 1), round(km_outside(square, 1, 3))
    (0.0, 111)
    """
    line = shapely.shortest_line(boundary, shapely.Point(lon, lat))
    (x1, y1), (x2, y2) = line.coords
    return math.hypot((x2 - x1) * math.cos(math.radians(lat)), y2 - y1) * 111.2


def rounding_km(lat: float, lon: float) -> float:
    """How far the stated decimals may put a point from its true place.

    >>> round(rounding_km(35.97, -84.36), 2), round(rounding_km(35.97715, -84.27333), 4)
    (0.56, 0.0006)
    """
    decimals = max(len(str(value).partition(".")[2]) for value in (lat, lon))
    return 0.5 * 10 ** -decimals * 111.2


def read_sites(database: Path, networks: list[str], deims: Path = Path("db/raw/deims")) -> dict[str, dict]:
    """Sites in the networks, with their boundaries and the names and codes to look for."""
    with database.open() as stream:
        records = yaml.load(stream, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))["sites"]
    sites = {}
    for record in records:
        registrations = record.get("network_registrations", [])
        if not {r["network"] for r in registrations} & set(networks):
            continue
        location = record.get("location", {})
        box = location.get("bounding_box")
        snapshot = deims / f"{next((r['network_id'] for r in registrations if r['network'] == 'DEIMS'), '')}.json"
        # The importer keeps a box only if the boundary contains the site's own point.
        boundary = json.loads(snapshot.read_text())["record"]["attributes"]["geographic"]["boundaries"] if box else None
        names = match_names([record["name"], *record.get("aliases", [])])
        sites[record["id"]] = {
            "id": record["id"], "name": record["name"], "boundary": shapely.from_wkt(boundary) if boundary else None,
            "names": [n for n in names if box or n.split()[-1] not in REGION],
            "code": next((r["network_id"] for r in registrations if r["network"] == "NEON"), None),
            "country": location.get("country"), "state": location.get("state_province"),
            "lat": location.get("latitude"), "lon": location.get("longitude"), "box": box,
            "broad": bool(box) and box_km2(box) > BROAD_KM2,
            "aquatic": record.get("site_type", {}).get("label") in WATER_BODIES}
    return sites


def as_minutes(value: float) -> float | None:
    """The coordinate if its decimals were really minutes, or None if they cannot be.

    >>> round(as_minutes(-96.35), 4), as_minutes(39.75)
    (-96.5833, None)
    """
    whole, fraction = divmod(abs(value), 1)
    return math.copysign(whole + fraction * 100 / 60, value) if fraction < 0.6 else None


def located(site: dict, lat: float | None, lon: float | None) -> bool:
    """Whether a point is in the site's box, or within RADIUS_KM of a site that has no box."""
    if lat is None or lon is None:
        return False
    if box := site["box"]:
        return box["south"] <= lat <= box["north"] and box["west"] <= lon <= box["east"]
    if site["lat"] is None:
        return False
    north, east = lat - site["lat"], (lon - site["lon"]) * math.cos(math.radians(site["lat"]))
    return math.hypot(north, east) * 111.2 <= RADIUS_KM


def classify(site: dict, sample: dict, title: str, codes: set[str]) -> tuple[str, str | None]:
    """("LINK", matched name) for a nearby sample that names the site, else (reason to hold, name)."""
    texts = [t for t in (sample["geo_loc_name"], sample["place_text"], sample["sample_name"]) if t]
    code = next((c for c in (neon_code(t, codes) for t in texts) if c), None)
    name = code if code and code == site["code"] else next((n for n in (names_site(site, t) for t in [*texts, title]) if n), None)
    if site["broad"]:
        return "BROAD_SITE", name
    if code and code != site["code"]:
        return "OTHER_PLACE", None
    if site["boundary"] and km_outside(site["boundary"], sample["lat"], sample["lon"]) > (
            BOUNDARY_SLACK_KM + rounding_km(sample["lat"], sample["lon"])):
        return "OUTSIDE_BOUNDARY", name
    if conflict(site, sample["country"], sample["geo_loc_name"]):
        return "OTHER_PLACE", name
    if LAB.search(" ".join([*texts, title, sample["organism"]])):
        return "LAB_MATERIAL", name
    if site["aquatic"] and LAND.search(sample["organism"]):
        return "OTHER_PLACE", name
    return ("LINK", name) if name else ("PLACE_ONLY", None)


def best_site(options: list[dict], neon_text: bool) -> dict:
    """One site per sample: NEON sites for NEON samples, then the longest name, then the nearest.

    >>> lter = {"site": "a", "neon": False, "name": "konza prairie", "km": 3.0}
    >>> neon = {"site": "b", "neon": True, "name": "konza prairie", "km": 1.0}
    >>> best_site([lter, neon], neon_text=True)["site"], best_site([lter, neon], neon_text=False)["site"]
    ('b', 'a')
    """
    return min(options, key=lambda o: (o["neon"] != neon_text, -len(o["name"] or ""), o["km"]))


def entrez_reference(database: str, uid: str) -> str:
    """Citable URL for a BioSample or BioProject, by Entrez UID.

    An accession in its place is unsafe: efetch keeps only its digits, so SAMEA, SAMD and
    PRJEB accessions return some other record or none. The validator's BIOSAMPLE: prefix
    does not work either.
    """
    return f"url:{EUTILS}/efetch.fcgi?db={database}&id={uid}&retmode=xml"


def quote(raw: str, label: str) -> str:
    """The value as written in the source, with its attribute label if too short to be checked alone.

    >>> quote("Denmark:Aalborg West", "geographic location")
    'Denmark:Aalborg West'
    >>> quote("USA:HARV", "geographic location")
    'geographic location">USA:HARV'
    """
    return raw if len(re.sub(r"\s", "", raw)) >= MIN_QUOTE else f'{label}">{raw}'


def quotes(content: str, site: dict, codes: set[str]) -> tuple[str | None, str | None]:
    """Verbatim (name, location) quotes from a BioSample record; the name may be absent.

    >>> xml = ('<Attribute attribute_name="geo_loc_name" display_name="geographic location">USA: Harvard Forest</Attribute>'
    ...        '<Attribute attribute_name="lat_lon">42.53 N 72.19 W</Attribute>')
    >>> quotes(xml, {"names": ["harvard forest"], "code": None}, set())
    ('USA: Harvard Forest', 'lat_lon">42.53 N 72.19 W')
    """
    values = [("Title", raw) for raw in re.findall(r"<Title>([^<]+)</Title>", content)]
    values += [("Sample name", raw) for raw in re.findall(r'<Id [^>]*db_label="Sample name"[^>]*>([^<]+)</Id>', content)]
    values = [(re.findall(r'"([^"]*)"', head)[-1], raw) for head, raw in
              re.findall(r"<Attribute ([^>]*)>([^<]+)</Attribute>", content)] + values
    text = {(label, raw): html.unescape(raw) for label, raw in values}
    named = [key for key, value in text.items()
             if names_site(site, value) or (site["code"] and neon_code(value, codes) == site["code"])]
    # A place attribute says more about where the sample came from than its title or name.
    named.sort(key=lambda key: (key[0] != "geographic location", key[0] in ("Title", "Sample name")))
    point = [(label, raw) for label, raw in values
             if re.fullmatch(r"lat_lon|latitude and longitude|.*\b(latitude|longitude)\b.*", label, re.I) and re.search(r"\d", raw)]
    joint = [key for key in point if re.fullmatch(r"lat_lon|latitude and longitude", key[0], re.I)]
    chosen = joint[:1] or sorted(point)[:2]
    location = quote(chosen[0][1], chosen[0][0]) if len(chosen) == 1 else " ... ".join(f'{label}">{raw}' for label, raw in chosen)
    return (quote(named[0][1], named[0][0]) if named else None), location or None


def entrez_lookup(accessions: list[str], path: Path, database: str, field: str, accession_key: str, value_key: str) -> dict[str, str]:
    """One summary value per accession from Entrez, kept in a JSON file between runs."""
    known = json.loads(path.read_text()) if path.exists() else {}
    missing = sorted(set(accessions) - known.keys())
    common = {"db": database, "retmode": "json"} | (
        {"api_key": os.environ["NCBI_API_KEY"]} if "NCBI_API_KEY" in os.environ else {})
    with httpx.Client(base_url=EUTILS, timeout=120, transport=httpx.HTTPTransport(retries=3)) as client:
        for start in range(0, len(missing), 200):
            batch = missing[start:start + 200]
            term = " OR ".join(f"{accession}[{field}]" for accession in batch)
            search = client.post("/esearch.fcgi", data=common | {"term": term, "retmax": 1000}).raise_for_status()
            found = json.loads(search.text, strict=False)["esearchresult"]["idlist"]
            summary = client.post("/esummary.fcgi", data=common | {"id": ",".join(found)}).raise_for_status()
            result = json.loads(summary.text, strict=False)["result"]
            known |= dict.fromkeys(batch, "") | {result[u][accession_key]: result[u][value_key] for u in result["uids"]}
            path.write_text(json.dumps(known, indent=0, sort_keys=True))
    return known


def fetch_titles(accessions: list[str], path: Path) -> dict[str, str]:
    """BioProject accession to title."""
    return entrez_lookup(accessions, path, "bioproject", "Project Accession", "project_acc", "project_title")


def fetch_uids(accessions: list[str], path: Path) -> dict[str, str]:
    """BioSample accession to Entrez UID."""
    return entrez_lookup(accessions, path, "biosample", "Accession", "accession", "uid")


def fetch_project_uids(accessions: list[str], path: Path) -> dict[str, str]:
    """BioProject accession to Entrez UID."""
    return entrez_lookup(accessions, path, "bioproject", "Project Accession", "project_acc", "uid")


def nearby(db: duckdb.DuckDBPyConnection, shards: str, sites: dict[str, dict]) -> list[dict]:
    """Every sample inside a site's box, or within RADIUS_KM of a site that has no box."""
    db.execute(f"""create or replace table sample as select * from read_parquet('{shards}')
        qualify row_number() over (partition by biosample order by lat is null) = 1""")
    db.execute("""create or replace table site (id text, lat double, lon double,
        west double, south double, east double, north double)""")
    db.executemany("insert into site values (?, ?, ?, ?, ?, ?, ?)", [
        [s["id"], s["lat"], s["lon"], *((s["box"] or {}).get(k) for k in ("west", "south", "east", "north"))]
        for s in sites.values()])
    db.execute("create or replace table place as select distinct lat, lon from sample where lat is not null and lon is not null")
    db.execute(f"""create or replace table near as
        select s.id site, p.lat, p.lon, {KM} km, true in_box from site s join place p
          on p.lat between s.south and s.north and p.lon between s.west and s.east
        union all
        select s.id, p.lat, p.lon, {KM}, false from site s join place p on p.lat between s.lat - 0.05 and s.lat + 0.05
          and abs(p.lon - s.lon) * cos(radians(s.lat)) < 0.05 where s.west is null and {KM} <= {RADIUS_KM}""")
    cursor = db.execute("select near.site, near.km, near.in_box, sample.* from near join sample using (lat, lon)")
    columns = [c[0] for c in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def group_key(sample: dict, project_sizes: dict[str, int], gold: dict[str, str]) -> tuple[str, str | None]:
    """The BioProject, or the GOLD study when the project was registered for one sample.

    >>> group_key({"biosample": "S1", "bioproject": "P1"}, {"P1": 1}, {"S1": "Gs1"})
    ('Gs1', 'Gs1')
    >>> group_key({"biosample": "S1", "bioproject": "P1"}, {"P1": 40}, {"S1": "Gs1"})
    ('P1', None)
    """
    study = gold.get(sample["biosample"])
    single = project_sizes[sample["bioproject"]] == 1
    return (study, study) if study and single else (sample["bioproject"], None)


def summarize(rows: list[dict], titles: dict[str, str], nmdc: set[str], gold: dict[str, str]) -> dict:
    """One link or held group from its samples; the example is the nearest sample."""
    example = min(rows, key=lambda r: (r["km"] is None, r["km"], r["biosample"]))
    dates = sorted(d for r in rows for d in re.findall(r"\b(?:19|20)\d\d(?:-\d\d(?:-\d\d)?)?", r["collection_date"] or ""))
    projects = sorted({r["bioproject"] for r in rows})
    return {"projects": projects, "title": titles.get(example["bioproject"], ""), "sample_count": len(rows),
            "example": example["biosample"], "example_project": example["bioproject"], "km": example["km"], "max_km": max((r["km"] or 0) for r in rows),
            "in_box": example["in_box"], "matched_name": example["name"], "geo_loc_name": example["geo_loc_name"] or "",
            "place_text": example["place_text"] or "", "sample_name": example["sample_name"] or "",
            "organism": example["organism"], "lat_lon": f"{example['lat']} {example['lon']}",
            "first_date": dates[0] if dates else "", "last_date": dates[-1] if dates else "",
            "nmdc": sum(r["biosample"] in nmdc for r in rows), "gold": sum(r["biosample"] in gold for r in rows)}


def named_elsewhere(db: duckdb.DuckDBPyConnection, sites: dict[str, dict]) -> list[dict]:
    """Samples naming a site but lying outside it, or having no coordinates."""
    by_word = defaultdict(list)
    for site in sites.values():
        for name in site["names"] if not site["broad"] else []:
            by_word[name.split()[0]].append((name, site))
    codes = {s["code"]: s for s in sites.values() if s["code"]}
    texts = db.execute("""select geo_loc_name, place_text, list(biosample) from sample
        group by all having coalesce(geo_loc_name, place_text) is not null""").fetchall()
    hits = {}
    for geo, place, accessions in texts:
        text = f"{geo or ''} | {place or ''}"
        padded = f" {normalize.__wrapped__(text)} "
        options = [(name, site) for word in set(padded.split()) for name, site in by_word.get(word, ()) if f" {name} " in padded]
        if code := neon_code(geo or "", codes.keys()):
            options = [(code, codes[code])]
        if options:
            chosen = best_site([{"site": s["id"], "neon": bool(s["code"]), "name": n, "km": 0} for n, s in options],
                               bool(NEON_TEXT.search(text) or code))
            hits |= dict.fromkeys(accessions, (chosen["site"], chosen["name"]))
    db.execute("create or replace temp table hit (biosample text, site text, name text)")
    if hits:
        db.execute("insert into hit select unnest(?), unnest(?), unnest(?)",
                   [list(hits), [s for s, _ in hits.values()], [n for _, n in hits.values()]])
    cursor = db.execute(f"""select hit.site, hit.name, {KM} km, false in_box, p.*
        from hit join sample p using (biosample) join site s on s.id = hit.site""")
    columns = [c[0] for c in cursor.description]
    rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
    for row in rows:
        site = sites[row["site"]]
        missing = row["lat"] is None or row["lon"] is None
        if conflict(site, row["country"], row["geo_loc_name"]):
            row["verdict"] = "OTHER_PLACE"
        elif missing:
            row["verdict"] = "NAME_NO_POINT"
        else:
            minutes = located(site, as_minutes(row["lat"]), as_minutes(row["lon"]))
            row["verdict"] = "NAME_AS_MINUTES" if minutes else "NAME_ELSEWHERE"
    return rows


@app.command()
def propose(
    database: Path = typer.Option(Path("db/sites/sites.yaml"), help="Assembled sites; run just build-db first"),
    cache: Path = typer.Option(CACHE),
    output: Path = typer.Option(STAGED),
    network: list[str] = typer.Option(["NEON", "DEIMS"]),
):
    """Match cached samples to sites; write links and held groups for review."""
    sites = read_sites(database, network)
    nmdc = set((cache / "nmdc.txt").read_text().split())
    with (cache / "gold.tsv").open() as handle:
        gold = {row["biosample"]: row["study"] for row in csv.DictReader(handle, delimiter="\t")}
    with duckdb.connect(config={"threads": 6, "memory_limit": "16GB"}) as db:
        rows = nearby(db, f"{cache}/shards/*.parquet", sites)
        sizes = dict(db.execute("select bioproject, count(*) from sample group by 1").fetchall())
        titles = fetch_titles([r["bioproject"] for r in rows if r["bioproject"]], cache / "titles.json")
        codes = {s["code"] for s in sites.values() if s["code"]}
        by_sample = defaultdict(list)
        for row in rows:
            row["verdict"], row["name"] = classify(sites[row["site"]], row, titles.get(row["bioproject"], ""), codes)
            row["neon"] = bool(sites[row["site"]]["code"])
            by_sample[row["biosample"]].append(row)
        kept = []
        for options in by_sample.values():
            first = options[0]
            text = " | ".join([*(first[k] or "" for k in ("geo_loc_name", "place_text", "sample_name")),
                               titles.get(first["bioproject"], "")])
            linked = [o for o in options if o["verdict"] == "LINK"]
            narrow = [o for o in options if o["verdict"] != "BROAD_SITE"]
            named = [o for o in narrow if o["name"]]
            kept.append(best_site(linked or named or narrow or options, bool(NEON_TEXT.search(text) or neon_code(text, codes))))
        accounted = {o["biosample"] for o in kept if o["name"]}
        elsewhere = [r for r in named_elsewhere(db, sites) if r["biosample"] not in accounted]
        moved = {r["biosample"] for r in elsewhere}
        kept = [r for r in kept if r["biosample"] not in moved] + elsewhere
    groups = defaultdict(list)
    for row in kept:
        if row["bioproject"]:
            groups[row["verdict"], row["site"], *group_key(row, sizes, gold)].append(row)
    output.mkdir(parents=True, exist_ok=True)
    records = [{"verdict": verdict, "site": site, "site_name": sites[site]["name"], "group": group, "gold_study": study or "",
                **summarize(members, titles, nmdc, gold)} for (verdict, site, group, study), members in sorted(groups.items(), key=str)]
    with (output / "candidates.json").open("w") as handle:
        json.dump({"generated": dt.date.today().isoformat(), "networks": network, "groups": records}, handle, indent=1)
    for verdict in sorted({r["verdict"] for r in records}):
        chosen = [r for r in records if r["verdict"] == verdict]
        typer.echo(f"{verdict}: {len(chosen)} groups, {sum(r['sample_count'] for r in chosen)} samples, "
                   f"{len({r['site'] for r in chosen})} sites")


def wilson(successes: int, total: int) -> tuple[float, float]:
    """95% confidence interval for a proportion.

    >>> [round(x, 3) for x in wilson(95, 100)]
    [0.888, 0.978]
    """
    z, share = 1.96, successes / total
    middle = share + z * z / (2 * total)
    spread = z * math.sqrt(share * (1 - share) / total + z * z / (4 * total * total))
    return (middle - spread) / (1 + z * z / total), (middle + spread) / (1 + z * z / total)


def read_labels(path: Path) -> list[dict]:
    with path.open() as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


@app.command()
def draw(
    output: Path = typer.Argument(..., help="New TSV to fill in"),
    links: int = 150,
    held: int = 30,
    seed: int = 1,
    staged: Path = typer.Option(STAGED),
    exclude: list[Path] = typer.Option([], help="Label files whose groups must not be drawn again"),
):
    """Draw random links and held groups for a reader to label yes, no or unclear."""
    groups = json.loads((staged / "candidates.json").read_text())["groups"]
    used = {(row["site"], row["group"]) for path in exclude for row in read_labels(path)}
    chooser = random.Random(seed)
    with output.open("x") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(LABEL_COLUMNS)
        for verdict in sorted({g["verdict"] for g in groups} - {"BROAD_SITE"}):
            pool = [g for g in groups if g["verdict"] == verdict and (g["site"], g["group"]) not in used]
            for group in chooser.sample(pool, min(links if verdict == "LINK" else held, len(pool))):
                writer.writerow([group.get(column, "") for column in LABEL_COLUMNS])


@app.command()
def evaluate(labels: Path = typer.Argument(...), staged: Path = typer.Option(STAGED)):
    """Precision of the rule, and the share of true groups it finds, from a labelled sample."""
    groups = json.loads((staged / "candidates.json").read_text())["groups"]
    sizes = Counter(g["verdict"] for g in groups)
    drawn = defaultdict(Counter)
    for row in read_labels(labels):
        drawn[row["verdict"]][row["label"]] += 1
    true = {}
    for verdict, counts in sorted(drawn.items()):
        total = counts.total()
        low, high = wilson(counts["yes"], total)
        true[verdict] = sizes[verdict] * counts["yes"] / total
        typer.echo(f"{verdict}: {counts['yes']} yes, {counts['no']} no, {counts['unclear']} unclear of {total}; "
                   f"{counts['yes'] / total:.1%} yes (95% CI {low:.1%} to {high:.1%}); about {true[verdict]:.0f} of {sizes[verdict]} groups")
    typer.echo(f"Estimated recall: {true['LINK'] / sum(true.values()):.0%} of true groups")


@app.command()
def fetch_evidence(staged: Path = typer.Option(STAGED), cache: Path = typer.Option(CACHE), workers: int = 3):
    """Cache the BioSample record behind each proposed link in references_cache/."""
    groups = [g for g in json.loads((staged / "candidates.json").read_text())["groups"] if g["verdict"] == "LINK"]
    uids = fetch_uids([g["example"] for g in groups], cache / "uids.json")
    fetcher = make_plugin().validator.fetcher

    def check(accession: str) -> str | None:
        source = fetcher.fetch(entrez_reference("biosample", uids[accession]))
        return None if source and f'accession="{accession}"' in source.content else accession

    with ThreadPoolExecutor(workers) as pool:
        wrong = [a for a in pool.map(check, sorted({g["example"] for g in groups})) if a]
    if wrong:
        raise typer.BadParameter(f"no record, or another sample's record, for {wrong}; run again to retry missing ones")
    typer.echo(f"{len(groups)} links have a cached record")


@app.command()
def publish(
    labels: list[Path] = typer.Argument(..., help="Label files, oldest first; the last must have tested the current rule"),
    database: Path = typer.Option(Path("db/sites/sites.yaml")),
    staged: Path = typer.Option(STAGED),
    cache: Path = typer.Option(CACHE),
    output: Path = typer.Option(Path("db/curated/sample_links/neon_deims.yaml")),
    retrieved_on: str = typer.Option(..., help="Date the mirror was read, YYYY-MM-DD"),
    accept_unread: bool = typer.Option(False, help="Also accept links no one has read; needs 95% measured precision"),
):
    """Write links with quotes from their cached BioSample records."""
    rounds = [[row for row in read_labels(path) if row["verdict"] == "LINK"] for path in labels]
    correct = sum(row["label"] == "yes" for row in rounds[-1])
    if accept_unread and correct < NEEDED_PRECISION * len(rounds[-1]):
        raise typer.BadParameter(f"only {correct} of {len(rounds[-1])} links in {labels[-1]} are right")
    # A label is about the sample that was read; it lapses if the rule now picks another.
    reviewed = {(row["site"], row["group"], row["example"]): row for rows in rounds for row in rows}
    data = json.loads((staged / "candidates.json").read_text())
    sites = read_sites(database, data["networks"])
    codes = {s["code"] for s in sites.values() if s["code"]}
    fetcher = make_plugin().validator.fetcher
    uids = json.loads((cache / "uids.json").read_text())
    links = []
    for group in (g for g in data["groups"] if g["verdict"] == "LINK"):
        label = reviewed.get((group["site"], group["group"], group["example"]))
        if label is None and not accept_unread or label and label["label"] == "unclear":
            continue
        status = "ACCEPTED_BY_RULE" if label is None else "ACCEPTED_BY_REVIEW" if label["label"] == "yes" else "REJECTED"
        reference = entrez_reference("biosample", uids[group["example"]])
        source = fetcher.fetch(reference)
        name, location = quotes(source.content, sites[group["site"]], codes)
        evidence = []
        if name is None:
            accession = group["example_project"]
            project = entrez_reference("bioproject", fetch_project_uids([accession], cache / "project_uids.json")[accession])
            fetcher.fetch(project)
            evidence.append({"reference": project, "supports": "PARTIAL", "snippet": html.escape(group["title"], quote=False),
                             "explanation": "Only the project's title names the site."})
        else:
            evidence.append({"reference": reference, "supports": "SUPPORT", "snippet": name})
        evidence.append({"reference": reference, "supports": "SUPPORT", "snippet": location})
        link = {"site": group["site"], "bioprojects": group["projects"], "gold_study": group["gold_study"],
                "project_title": group["title"], "status": status, "matched_name": group["matched_name"],
                "sample_count": group["sample_count"], "nmdc_sample_count": group["nmdc"], "gold_sample_count": group["gold"],
                "first_collected": group["first_date"], "last_collected": group["last_date"], "example_sample": group["example"],
                "distance_km": round(group["km"], 2), "max_distance_km": round(group["max_km"], 2),
                "in_boundary": group["in_box"], "evidence": evidence, "notes": label["reason"] if label else ""}
        links.append({key: value for key, value in link.items() if value != ""})
    output.parent.mkdir(parents=True, exist_ok=True)
    header = {"source_url": f"{BUCKET}/?list-type=2&prefix=sra/metadata/", "retrieved_on": dt.date.fromisoformat(retrieved_on).isoformat()}
    output.write_text("# Written by just publish-sample-links; change the labels or the rule, not this file.\n"
                      + yaml.safe_dump(header | {"sample_links": links}, sort_keys=False, allow_unicode=True, width=110))
    typer.echo(f"{dict(Counter(link['status'] for link in links))} written to {output}")


if __name__ == "__main__":
    app()

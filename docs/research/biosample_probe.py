# /// script
# requires-python = ">=3.11"
# dependencies = ["duckdb>=1.1", "pyyaml", "typer"]
# ///
"""Feasibility probe: which NCBI BioSamples fall at, or name, site-kb sites?

Reads the public SRA metadata parquet mirror, so it sees only BioSamples with SRA runs.
Delete .cache/biosample/shards before refreshing: the mirror renames its files daily.

    uv run docs/research/biosample_probe.py extract     # ~6 GB read, cached per shard
    just build-db && uv run docs/research/biosample_probe.py sites
    uv run docs/research/biosample_probe.py measure     # ~1 minute
    uv run docs/research/biosample_probe.py clusters
    uv run docs/research/biosample_probe.py overlap nmdc.txt gold.txt
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import urllib.request

import duckdb
import typer
import yaml

app = typer.Typer()
BUCKET = "https://sra-pub-metadata-us-east-1.s3.amazonaws.com"
CACHE = Path(".cache/biosample")
# Distinctive names for the probed sites; matched case-insensitively against all attributes.
NAMES = ["bartlett experimental forest", "harvard forest", "konza", "niwot", "toolik", "h.?j.? ?andrews", "andrews experimental forest",
         "hubbard brook", "cedar creek", "willow creek", "aalborg (west|vest)", "aalw", "pickard", "ropec", "ameriflux",
         "national ecological observatory", "neonscience"]


# Probed sites: label, site-kb record, name pattern (against sample name and all attributes).
PROBES = [
    ("NEON Bartlett", "site_kb:bartlett-experimental-forest-neon", r"bartlett experimental forest|\bBART_\d"),
    ("NEON Harvard Forest", "site_kb:harvard-forest-quabbin-watershed-neon", r"harvard forest|\bHARV_\d"),
    ("NEON Konza", "site_kb:konza-prairie-biological-station-neon", r"\bkonza|\bKONZ_\d"),
    ("NEON Niwot Ridge", "site_kb:niwot-ridge-neon", r"\bniwot|\bNIWO_\d"),
    ("NEON Toolik", "site_kb:toolik-field-station-neon", r"\btoolik|\bTOOL_\d"),
    ("LTER H.J. Andrews", "site_kb:deims-h_j_andrews_experimental_forest_-_united_states_of_america", r"h\.? ?j\.? ?andrews|andrews experimental forest"),
    ("LTER Hubbard Brook", "site_kb:deims-hubbard_brook_experimental_forest_-_united_states_of_america", r"hubbard brook"),
    ("LTER Cedar Creek", "site_kb:deims-cedar_creek_ecosystem_science_reserve_-_united_states_of_america", r"cedar creek"),
    ("AmeriFlux US-Ha1", "site_kb:ameriflux-us-ha1", r"harvard forest|\bUS-Ha1\b"),
    ("AmeriFlux US-NR1", "site_kb:ameriflux-us-nr1", r"\bniwot|\bUS-NR1\b"),
    ("AmeriFlux US-WCr", "site_kb:ameriflux-us-wcr", r"willow creek|\bUS-WCr\b"),
    ("WWTP Aalborg West", "site_kb:wwtp-aalborg-west", r"aalborg[ _]?(w|west|vest)\b|aalborg_west|\baalw\b"),
    ("WWTP Pickard (ROPEC)", "site_kb:wwtp-robert-o-pickard", r"pickard environmental|\bROPEC\b"),
]
KM = """2 * 6371 * asin(sqrt(least(1, pow(sin(radians(b.lat - s.lat) / 2), 2)
    + cos(radians(s.lat)) * cos(radians(b.lat)) * pow(sin(radians(b.lon - s.lon) / 2), 2))))"""


HOST = "human|gut|mouse|oral|skin|feces|rat |bovine|pig "
STATION = "field station|research station|biological station|reserve|experimental (forest|station|farm)|lter|observatory|research (forest|site)"


def minutes(column: str) -> str:
    """SQL reading the decimals of a coordinate as minutes: 39.05 becomes 39 + 5/60."""
    return f"(sign({column}) * (floor(abs({column})) + (abs({column}) % 1) * 100 / 60))"


def attribute(keys: str) -> str:
    """SQL for the first value of an SRA `jattr` key, which is a string or a list of strings."""
    return f"""nullif(regexp_extract(jattr, '"(?:{keys})_sam[^"]*": \\[?"([^"]*)"', 1), '')"""


EXTRACT = f"""
copy (
  with raw as (
    select biosample, bioproject, center_name, organism, sample_name, librarysource, jattr,
      {attribute("lat_lon|latitude_and_longitude|geographic_location__latitude_and_longitude_")} lat_lon,
      {attribute("geographic_location__latitude_|latitude|lat")} lat_text,
      {attribute("geographic_location__longitude_|longitude|lon")} lon_text,
      array_to_string(geo_loc_name_sam, '; ') geo_loc_name, geo_loc_name_country_calc country,
      {attribute("env_broad_scale|broad_scale_environmental_context|env_biome|environment__biome_")} env_broad_scale,
      {attribute("env_local_scale|local_environmental_context|env_feature|environment__feature_")} env_local_scale,
      {attribute("env_medium|environmental_medium|env_material|environment__material_")} env_medium,
      regexp_matches(jattr || ' ' || coalesce(sample_name, ''), '(?i)\\b({"|".join(NAMES)})') named
    from read_parquet('{{url}}') where biosample is not null
  ), pair as (
    select *, regexp_extract(lat_lon, '^\\s*([0-9.]+)\\s*°?\\s*([NSns])[ ,]*([0-9.]+)\\s*°?\\s*([EWew])\\s*$', ['a', 'ns', 'o', 'ew']) p,
      regexp_extract(lat_text, '^\\s*(-?[0-9.]+)', 1) lat_num, regexp_extract(lon_text, '^\\s*(-?[0-9.]+)', 1) lon_num
    from raw
  ), parsed as (
    select * exclude (p, lat_num, lon_num),
      coalesce(try_cast(p.a as double) * if(upper(p.ns) = 'S', -1, 1), try_cast(lat_num as double)) lat,
      coalesce(try_cast(p.o as double) * if(upper(p.ew) = 'W', -1, 1), try_cast(lon_num as double)) lon,
      if(p.a <> '', p.a || ' ' || p.o, lat_num || ' ' || lon_num) digits
    from pair
  )
  select biosample, any_value(bioproject) bioproject, any_value(center_name) center_name, any_value(organism) organism,
    any_value(sample_name) sample_name, any_value(lat_lon) lat_lon, any_value(lat) lat, any_value(lon) lon, any_value(digits) digits,
    any_value(geo_loc_name) geo_loc_name, any_value(country) country, any_value(env_broad_scale) env_broad_scale,
    any_value(env_local_scale) env_local_scale, any_value(env_medium) env_medium, bool_or(librarysource like 'META%') meta,
    bool_or(named) named, any_value(if(named, jattr, null)) attributes
  from parsed group by biosample
) to '{{target}}' (format parquet, compression zstd)
"""


@app.command()
def extract(limit: int = typer.Option(None, help="Only the first N of the mirror's shards"), workers: int = 5):
    """Reduce each shard to one row per BioSample, skipping shards already cached."""
    listing = urllib.request.urlopen(f"{BUCKET}/?list-type=2&prefix=sra/metadata/").read().decode()
    keys = re.findall(r"<Key>([^<]+)</Key>", listing)[:limit]
    (CACHE / "shards").mkdir(parents=True, exist_ok=True)

    def one(key: str) -> None:
        target = CACHE / "shards" / f"{key.rsplit('/', 1)[1]}.parquet"
        if not target.exists():
            partial = target.with_suffix(".partial")
            with duckdb.connect(config={"threads": 2, "memory_limit": "4GB"}) as db:
                db.execute(EXTRACT.format(url=f"{BUCKET}/{key}", target=partial))
            partial.rename(target)
        typer.echo(target.name)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, keys))


@app.command()
def sites(database: Path = Path("db/sites/sites.yaml")):
    """Flatten assembled site points and boxes to a table."""
    with database.open() as stream:
        records = yaml.load(stream, Loader=yaml.CSafeLoader)["sites"]
    rows = []
    for site in records:
        location = site.get("location", {})
        box = location.get("bounding_box") or {}
        networks = ",".join(sorted({r["network"] for r in site.get("network_registrations", [])}))
        rows.append([site["id"], site["name"], networks, location.get("country"), location.get("latitude"), location.get("longitude"),
                     box.get("west"), box.get("south"), box.get("east"), box.get("north")])
    with duckdb.connect() as db:
        db.execute("create table s (id text, name text, networks text, country text, lat double, lon double,"
                   " west double, south double, east double, north double)")
        db.executemany("insert into s values (?,?,?,?,?,?,?,?,?,?)", rows)
        db.execute(f"copy s to '{CACHE / 'sites.parquet'}'")
    typer.echo(f"{len(rows)} sites")


@app.command()
def measure():
    """Join samples to sites and print the tables quoted in biosample-mining-strategy.md."""
    db = duckdb.connect(str(CACHE / "probe.duckdb"), config={"threads": 6, "memory_limit": "24GB"})
    db.execute(f"""create or replace table sample as
        select * exclude (lat, lon, digits, p), if(valid, lat, null) lat, if(valid, lon, null) lon, if(valid, decimals, null) decimals
        from (select *, lat between -90 and 90 and lon between -180 and 180 and not (lat = 0 and lon = 0) valid,
                least(length(split_part(p[1], '.', 2)), length(split_part(p[2], '.', 2))) decimals
              from (select *, string_split(digits, ' ') p,
                      row_number() over (partition by biosample order by (attributes is null), (lat is null)) k
                    from '{CACHE}/shards/*.parquet') where k = 1)""")
    db.execute(f"create or replace table site as select * from '{CACHE}/sites.parquet'")
    db.execute("""create or replace table place as select row_number() over () place, lat, lon, count(*) samples,
        count(distinct bioproject) projects from sample where lat is not null and lon is not null group by lat, lon""")
    db.execute(f"""create or replace table near as select s.id, b.place, {KM} km from site s join place b
        on b.lat between s.lat - 0.1 and s.lat + 0.1 and abs(b.lon - s.lon) * cos(radians(s.lat)) < 0.1 where {KM} <= 10""")
    db.execute("""create or replace table boxed as select s.id, b.place from site s join place b
        on b.lat between s.south and s.north and b.lon between s.west and s.east""")
    db.sql("""select count(*) samples, count(lat_lon) lat_lon_present, count(lat) usable_point, count(geo_loc_name) geo_loc_name,
        count(*) filter (geo_loc_name not like '%:%') country_only, count(env_broad_scale) triad_present,
        count(*) filter (regexp_matches(concat(env_broad_scale, env_local_scale, env_medium), 'ENVO')) triad_with_envo from sample""").show()
    db.sql("select decimals, count(*) samples, round(100 * count(*) / sum(count(*)) over (), 1) pct from sample "
           "where lat is not null group by 1 order by 1").show(max_rows=20)
    db.execute("create or replace table probes (probe text, id text)")
    db.executemany("insert into probes values (?, ?)", [(label, identifier) for label, identifier, _ in PROBES])
    db.execute("drop table if exists hits")
    for label, identifier, pattern in PROBES:
        db.execute("""create or replace temp table hit as
            select b.*, n.km, x.place is not null in_box, regexp_matches(concat_ws(' ', attributes, sample_name, geo_loc_name), ?, 'i') by_name
            from sample b left join place p on p.lat = b.lat and p.lon = b.lon
            left join near n on n.place = p.place and n.id = ? left join boxed x on x.place = p.place and x.id = ?
            where n.km is not null or x.place is not null or by_name""", [pattern, identifier, identifier])
        db.execute("create table if not exists hits as select ''::text probe, * from hit limit 0")
        db.execute("insert into hits select ?, * from hit", [label])
    # Degrees and minutes typed as decimal degrees: 39.05 N 96.35 W meaning 39 deg 05 min N, 96 deg 35 min W.
    db.execute("""create or replace temp table remapped as select h.probe, h.biosample, """ + KM.replace("b.lat", minutes("h.lat")).replace("b.lon", minutes("h.lon")) + """ km
        from hits h join probes using (probe) join site s using (id)
        where by_name and h.lat is not null and h.km is null and not coalesce(in_box, false) and abs(h.lat) % 1 < 0.6 and abs(h.lon) % 1 < 0.6""")
    db.sql("""select probe, count(*) filter (in_box) box, count(*) filter (km <= 1) km1, count(*) filter (km <= 5) km5,
        count(*) filter (by_name) named, count(*) filter (by_name and lat is null) named_no_point,
        count(*) filter (by_name and (km <= 5 or in_box)) named_near, count(*) filter (by_name and km > 5 and not coalesce(in_box, false)) named_5_10,
        count(*) filter (by_name and lat is not null and km is null and not coalesce(in_box, false)) named_far,
        (select count(*) from remapped r where r.probe = hits.probe and r.km <= 10) far_if_minutes,
        count(distinct bioproject) filter (by_name or km <= 5 or in_box) projects from hits group by 1 order by 1""").show(max_width=220)
    db.execute(f"""create or replace table field as select * from sample
        where lat is not null and regexp_matches(organism, 'metagenome', 'i') and not regexp_matches(organism, '{HOST}', 'i')""")
    db.execute("""create or replace table match as select n.id, n.km, f.biosample, f.bioproject from near n join place p using (place)
        join field f on f.lat = p.lat and f.lon = p.lon where n.km <= 5""")
    db.sql("""select (select count(*) from field) field_samples, count(distinct biosample) near5, count(distinct biosample) filter (km <= 1) near1,
        count(distinct id) sites5, count(distinct id) filter (km <= 1) sites1, count(distinct (id, bioproject)) pairs5,
        count(distinct (id, bioproject)) filter (km <= 1) pairs1 from match""").show()
    db.sql("""select least(sites, 5) sites_within_5km, count(*) samples from (select count(distinct id) sites from match group by biosample)
        group by 1 order by 1""").show()


@app.command()
def clusters():
    """Field samples more than 5 km from, and outside the box of, every site, gridded at 0.05 degrees."""
    db = duckdb.connect(str(CACHE / "probe.duckdb"), config={"threads": 6, "memory_limit": "24GB"})
    db.execute(f"""create or replace table cell as select count(*) n, count(distinct bioproject) projects, count(distinct center_name) centers,
        round(avg(lat), 3) lat, round(avg(lon), 3) lon, mode(organism) organism, mode(geo_loc_name) place,
        count(*) filter (regexp_matches(geo_loc_name, '{STATION}', 'i')) station_named,
        mode(geo_loc_name) filter (regexp_matches(geo_loc_name, '{STATION}', 'i')) station
        from field f where not exists (select 1 from place p join near n using (place) where p.lat = f.lat and p.lon = f.lon and n.km <= 5)
        and not exists (select 1 from place p join boxed using (place) where p.lat = f.lat and p.lon = f.lon)
        group by floor(f.lat / 0.05), floor(f.lon / 0.05)""")
    recurrent = "n >= 20 and projects >= 3 and centers >= 2"
    db.sql(f"""select sum(n) unmatched_samples, count(*) cells, count(*) filter ({recurrent}) recurrent,
        count(*) filter ({recurrent} and station_named >= 5) recurrent_named_station,
        count(*) filter ({recurrent} and regexp_matches(organism, 'wastewater|sludge|sewage')) recurrent_wastewater from cell""").show()
    db.sql(f"select lat, lon, n, projects, centers, station_named, station from cell where {recurrent} and station_named >= 5 "
           "order by centers desc, n desc limit 25").show(max_width=220, max_rows=25)


@app.command()
def overlap(accessions: list[Path]):
    """Count probe candidates listed in files of BioSample accessions, one per line (e.g. from NMDC and GOLD)."""
    db = duckdb.connect(str(CACHE / "probe.duckdb"), read_only=True)
    for path in accessions:
        typer.echo(path)
        db.sql(f"""with known as (select distinct column0 id from read_csv('{path}', header=false, columns={{'column0': 'varchar'}}))
            select probe, count(*) candidates, count(*) filter (biosample in (from known)) known from hits
            where by_name or km <= 5 or in_box group by 1 union all
            select '~ all field samples', count(*), count(*) filter (biosample in (from known)) from field order by 1""").show()


if __name__ == "__main__":
    app()

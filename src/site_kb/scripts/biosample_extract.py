"""Reduce the public SRA metadata mirror to one row per field BioSample.

The mirror (https://www.ncbi.nlm.nih.gov/sra/docs/sra-aws-download/) covers BioSamples
that have sequencing runs. "Field" means the organism is a metagenome that is not
obviously from a host or gut. See docs/research/biosample-mining-strategy.md.
"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re

import duckdb
import httpx
import typer

app = typer.Typer()
BUCKET = "https://sra-pub-metadata-us-east-1.s3.amazonaws.com"
CACHE = Path(".cache/biosample-links")
HOST = "human|gut|mouse|oral|skin|feces|rat |bovine|pig "
# Attributes whose values can name a place. Keys in the mirror end in _sam, plus a type suffix.
PLACE_KEYS = ("site|locat|locality|station|isolation_source|region|plot|project_name|description|title|"
              "env_local_scale|local_environmental|habitat|watershed|lake|forest|river|collection_place|area")
NOT_PLACE_KEYS = "body_site|latitude|longitude|lat_lon|location__depth|location__elevation|date"
PAIR = r"^\s*([0-9.]+)\s*°?\s*([NSns])[ ,]*([0-9.]+)\s*°?\s*([EWew])\s*$"
NUMBER = r"^\s*(-?[0-9]+\.?[0-9]*)"


def first(keys: str) -> str:
    """SQL for the first attribute whose key is one of `keys`."""
    return f"list_extract(list_filter(attributes, lambda a: regexp_matches(a.k, '^({keys})_sam')), 1).v"


def extract_sql(source: str) -> str:
    """SQL reducing a mirror file, or any table shaped like one, to field BioSamples."""
    return f"""
with raw as (
  select biosample, bioproject, center_name, organism, sample_name, array_to_string(geo_loc_name_sam, '; ') geo_loc_name,
    geo_loc_name_country_calc country, array_to_string(collection_date_sam, '; ') collection_date,
    {first("lat_lon|latitude_and_longitude|geographic_location__latitude_and_longitude_")} lat_lon,
    {first("geographic_location__latitude_|latitude|lat")} lat_text,
    {first("geographic_location__longitude_|longitude|lon")} lon_text,
    array_to_string(list_transform(list_filter(attributes, lambda a: regexp_matches(a.k, '{PLACE_KEYS}')
      and a.k like '%_sam%' and not regexp_matches(a.k, '{NOT_PLACE_KEYS}')), lambda a: a.v), ' | ') place_text
  from {source}
  where biosample is not null and regexp_matches(organism, 'metagenome', 'i') and not regexp_matches(organism, '{HOST}', 'i')
), pair as (
  select *, regexp_extract(lat_lon, '{PAIR}', ['lat', 'ns', 'lon', 'ew']) p,
    regexp_extract(lat_text, '{NUMBER}', 1) lat_number, regexp_extract(lon_text, '{NUMBER}', 1) lon_number
  from raw
), parsed as (
  select * exclude (p, lat_number, lon_number),
    coalesce(try_cast(p.lat as double) * if(upper(p.ns) = 'S', -1, 1), try_cast(lat_number as double)) lat,
    coalesce(try_cast(p.lon as double) * if(upper(p.ew) = 'W', -1, 1), try_cast(lon_number as double)) lon
  from pair
)
select biosample, any_value(bioproject) bioproject, any_value(center_name) center_name, any_value(organism) organism,
  any_value(sample_name) sample_name, any_value(geo_loc_name) geo_loc_name, any_value(country) country,
  any_value(collection_date) collection_date, any_value(place_text) place_text, any_value(lat_lon) lat_lon,
  any_value(if(ok, lat, null)) lat, any_value(if(ok, lon, null)) lon
from (select *, coalesce(lat between -90 and 90 and lon between -180 and 180 and not (lat = 0 and lon = 0), false) ok from parsed)
group by biosample"""


def shard_keys(listing: str) -> list[str]:
    """Object keys in an S3 listing.

    >>> shard_keys("<Contents><Key>sra/metadata/1_a</Key></Contents><Contents><Key>sra/metadata/1_b</Key></Contents>")
    ['sra/metadata/1_a', 'sra/metadata/1_b']
    """
    return re.findall(r"<Key>([^<]+)</Key>", listing)


@app.command()
def main(
    cache: Path = typer.Option(CACHE),
    limit: int = typer.Option(None, help="Read only the first N of about 30 mirror files"),
    workers: int = typer.Option(5),
):
    """Read the mirror (about 7 GB) into one Parquet file per mirror file, resuming if interrupted."""
    keys = shard_keys(httpx.get(f"{BUCKET}/?list-type=2&prefix=sra/metadata/").raise_for_status().text)[:limit]
    shards = cache / "shards"
    shards.mkdir(parents=True, exist_ok=True)
    wanted = {f"{Path(key).name}.parquet" for key in keys}
    stale = {path.name for path in shards.glob("*.parquet")} - wanted
    if stale:
        raise typer.BadParameter(f"{shards} holds {len(stale)} files from another mirror version; remove them first")

    def reduce(key: str) -> None:
        target = shards / f"{Path(key).name}.parquet"
        if target.exists():
            return
        partial = target.with_suffix(".partial")
        with duckdb.connect(config={"threads": 2, "memory_limit": "5GB"}) as db:
            query = extract_sql(f"read_parquet('{BUCKET}/{key}')")
            db.execute(f"copy ({query}) to '{partial}' (format parquet, compression zstd)")
        partial.rename(target)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(reduce, keys))
    with duckdb.connect() as db:
        count = db.execute(f"select count(*) from '{shards}/*.parquet'").fetchone()[0]
    typer.echo(f"{count} field BioSample rows from {len(keys)} mirror files in {shards}")


if __name__ == "__main__":
    app()

"""List the NCBI BioSamples that NMDC and GOLD already describe, with GOLD study IDs."""

import csv
import html
from pathlib import Path
import re
import zipfile

import httpx
import typer

app = typer.Typer()
NMDC = "https://api.microbiomedata.org/nmdcschema/biosample_set"
GOLD = "https://gold.jgi.doe.gov/download?mode=site_excel"
CACHE = Path(".cache/biosample-links")
GOLD_COLUMNS = {"NCBI BIOPROJECT ACCESSION": "bioproject", "NCBI BIOSAMPLE ACCESSION": "biosample",
                "STUDY GOLD ID": "study", "BIOSAMPLE GOLD ID": "gold_biosample"}
CELL = re.compile(rb'<c r="([A-Z]+)\d+"[^>]*?(?<!/)>(.*?)</c>', re.S)
VALUE = re.compile(rb"<(?:t|v)(?: [^>]*)?>(.*?)</(?:t|v)>", re.S)


def cells(row: bytes) -> dict[str, str]:
    """Column letter to text for one worksheet row.

    >>> cells(b'<row r="2"><c r="A2" t="inlineStr"><is><t>Gp1</t></is></c><c r="B2"/><c r="C2"><v>7</v></c>')
    {'A': 'Gp1', 'C': '7'}
    """
    return {column.decode(): html.unescape(b"".join(VALUE.findall(body)).decode()) for column, body in CELL.findall(row)}


def sheet_rows(stream):
    """Rows of one worksheet as column-letter dictionaries, without reading it whole."""
    buffer = b""
    while chunk := stream.read(1 << 24):
        *rows, buffer = (buffer + chunk).split(b"</row>")
        yield from map(cells, rows)


def gold_projects(workbook: Path):
    """Rows of GOLD's project sheet, found by its header; the sheet is over 1 GB of XML."""
    with zipfile.ZipFile(workbook) as archive:
        for name in sorted(n for n in archive.namelist() if n.startswith("xl/worksheets/sheet")):
            with archive.open(name) as stream:
                rows = sheet_rows(stream)
                header = {column: GOLD_COLUMNS[text] for column, text in next(rows, {}).items() if text in GOLD_COLUMNS}
                if len(header) == len(GOLD_COLUMNS):
                    for values in rows:
                        yield {field: values.get(column, "") for column, field in header.items()}


@app.command()
def main(cache: Path = typer.Option(CACHE)):
    """Write nmdc.txt (accessions) and gold.tsv (accession, study) to the cache."""
    cache.mkdir(parents=True, exist_ok=True)
    accessions, token = set(), None
    with httpx.Client(timeout=120) as client:
        while True:
            params = {"max_page_size": 2000} | ({"page_token": token} if token else {})
            page = client.get(NMDC, params=params).raise_for_status().json()
            for sample in page["resources"]:
                accessions |= {i.removeprefix("biosample:") for i in sample.get("insdc_biosample_identifiers", [])}
            token = page.get("next_page_token")
            if not token:
                break
    (cache / "nmdc.txt").write_text("\n".join(sorted(accessions)) + "\n")
    workbook = cache / "goldData.xlsx"
    if not workbook.exists():
        partial = workbook.with_suffix(".partial")
        with httpx.stream("GET", GOLD, timeout=600) as response, partial.open("wb") as handle:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                handle.write(chunk)
        partial.rename(workbook)
    pairs = {(row["biosample"], row["study"]) for row in gold_projects(workbook) if row["biosample"] and row["gold_biosample"]}
    with (cache / "gold.tsv").open("w") as handle:
        writer = csv.writer(handle, delimiter="\t", lineterminator="\n")
        writer.writerow(["biosample", "study"])
        writer.writerows(sorted(pairs))
    typer.echo(f"{len(accessions)} NMDC and {len({b for b, _ in pairs})} GOLD BioSample accessions")


if __name__ == "__main__":
    app()

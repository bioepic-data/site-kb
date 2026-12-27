"""Check every quote in the curated files against the cached source text.

This is linkml-reference-validator's own check, run on the curated files so that
no assembly is needed, plus the rules it does not state: each relation and mapping
has a quote or an explicit request for one, and each source is in references_cache/.
"""

from functools import lru_cache
from pathlib import Path

from linkml.validator import Validator
from linkml_reference_validator.cli.shared import load_validation_config
from linkml_reference_validator.plugins.reference_validation_plugin import ReferenceValidationPlugin
from linkml_reference_validator.validation.supporting_text_validator import SupportingTextValidator
import typer
import yaml

ROOT = Path(__file__).parents[3]
SCHEMA = ROOT / "src/site_kb/schema/site_kb.yaml"
TARGETS = {
    "harmonization": "SiteHarmonizationCollection",
    "variable_mappings": "VariableMappingCollection",
    "classification_mappings": "ClassificationMappingCollection",
    "sample_links": "SiteSampleLinkCollection",
    "sites": "SiteCollection",
    "overrides": "SiteCollection",
}
app = typer.Typer()


class MemoizedValidator(SupportingTextValidator):
    """Normalizes each source once; an ontology file is quoted by many mappings."""

    normalize_text = staticmethod(lru_cache(maxsize=None)(SupportingTextValidator.normalize_text))


def make_plugin(root: Path = ROOT) -> ReferenceValidationPlugin:
    config = load_validation_config(ROOT / ".linkml-reference-validator.yaml", load_custom_sources=False)
    config.cache_dir = ROOT / config.cache_dir
    config.reference_base_dir = root
    config.fetch_full_text = False
    plugin = ReferenceValidationPlugin(config=config)
    plugin.validator = MemoizedValidator(config)
    return plugin


def claims(data: dict) -> list[tuple[str, dict]]:
    """Each relation, mapping or sample link with a readable name.

    >>> claims({"relations": [{"subject": "a", "predicate": "PART_OF", "object": "b"}]})[0][0]
    'a PART_OF b'
    """
    found = [(f"{r['subject']} {r['predicate']} {r['object']}", r) for r in data.get("relations") or []]
    for m in data.get("mappings") or []:
        source = m.get("source_id") or f"{m['scheme']}={m['value']}"
        found.append((f"{source} {m['relation']} {m['target']['id']}", m))
    found += [(f"{link['site']} sampled by {link['bioprojects'][0]}", link) for link in data.get("sample_links") or []]
    return found


def is_open(claim: dict) -> bool:
    """Whether support for this claim is still being looked for."""
    return any("full_text_request" in e for e in claim["evidence"])


def rule_errors(data: dict, fetcher) -> list[str]:
    """Problems that need no quote comparison. Never touches the network."""
    errors = []
    for name, claim in claims(data):
        for item in claim["evidence"]:
            reference = item["reference"]
            if not item.get("snippet") and "full_text_request" not in item:
                errors.append(f"{name}: {reference} has neither a snippet nor a full_text_request")
            if reference.startswith("file:"):
                cached = (fetcher.config.reference_base_dir / reference.removeprefix("file:")).is_file()
            else:
                cached = fetcher.get_cache_path(fetcher.normalize_reference_id(reference)).is_file()
            if not cached:
                errors.append(f"{name}: {reference} is not cached; run just fetch-reference, read it and commit it")
            elif "example_sample" in claim and not any(
                    f'accession="{a}"' in fetcher.fetch(reference).content for a in [claim["example_sample"], *claim["bioprojects"]]):
                errors.append(f"{name}: {reference} is not the record of the linked sample or project")
            elif "reference_title" in item and item["reference_title"] != fetcher.fetch(reference).title:
                errors.append(f"{name}: reference_title is not the cached title of {reference}")
        if not is_open(claim) and not any(e.get("snippet") and e["supports"] in {"SUPPORT", "PARTIAL"}
                                          for e in claim["evidence"]):
            errors.append(f"{name}: no supporting quote")
    return errors


def check_file(path: Path, target: str, plugin: ReferenceValidationPlugin) -> tuple[list[str], dict]:
    data = yaml.safe_load(path.read_text())
    errors = rule_errors(data, plugin.validator.fetcher)
    counts = {"claims": len(claims(data)), "open": sum(is_open(c) for _, c in claims(data)), "quotes": 0}
    if not errors:
        report = Validator(schema=str(SCHEMA), validation_plugins=[plugin]).validate(data, target_class=target)
        errors = [f"{r.instantiates}: {r.message}" for r in report.results]
        counts["quotes"] = plugin.snippets_checked
    return errors, counts


@app.command()
def main(curated_dir: Path = typer.Option(ROOT / "db/curated")):
    """Fail if a curated quote is not in its cached source, or a claim has no quote and no request."""
    plugin = make_plugin()
    failed = False
    for directory, target in TARGETS.items():
        for path in sorted((curated_dir / directory).glob("*.yaml")):
            errors, counts = check_file(path, target, plugin)
            for error in errors:
                typer.echo(f"ERROR {directory}/{path.name}: {error}")
            failed |= bool(errors)
            typer.echo(f"{directory}/{path.name}: {counts['quotes']} quotes checked; {counts['claims']} relations, "
                       f"mappings or links, {counts['open']} with support still to find")
    if failed:
        raise typer.Exit(1)


if __name__ == "__main__":
    app()

"""Append-only curation history under history/, following the mechmaker convention.

One record per session per target, written once and never edited, at
history/<kind-dir>/<slug>/<TIMESTAMP>-<actor>-<shortid>.yaml. The schema is
mechmaker's history.yaml, vendored byte-identical. Scaffold records with
`just new-history`; do not write them or their filenames by hand.
"""

import datetime as dt
from functools import cache
import hashlib
from pathlib import Path
import subprocess
from typing import Optional

from linkml.validator import Validator
from linkml.validator.plugins import JsonschemaValidationPlugin
import typer
import yaml

app = typer.Typer(help=__doc__)
SCHEMA = Path(__file__).parents[1] / "schema" / "history.yaml"
HISTORY_DIR = Path("history")
REPO_URL = "https://github.com/bioepic-data/site-kb"
SCHEMA_TARGET = "src/site_kb/schema/site_kb.yaml"
# The uneven pluralization matches mechmaker and the other Mechs.
KIND_DIRS = {
    "record": "records",
    "schema": "schema",
    "mapping": "mappings",
    "report": "reports",
    "infrastructure": "infrastructure",
    "other": "other",
}
MAPPING_LAYERS = {"classification_mappings", "harmonization", "sample_links", "variable_mappings"}
# The schema rejects details that start with this text.
PLACEHOLDER = (
    "TODO: replace this placeholder before committing.\n"
    "What was done, what evidence or provider was used, how it was validated, "
    "and anything deliberately left undone."
)


def target_for(path: str) -> tuple[str, str, str] | None:
    """Kind, slug, and target path of a data or schema file; None for anything else.

    Site files use their stem, as in a Mech. Other layers add the layer name,
    because stems repeat across layers. An import is one target per source.

    >>> target_for("db/curated/sites/ngee_arctic.yaml")
    ('record', 'ngee_arctic', 'db/curated/sites/ngee_arctic.yaml')
    >>> target_for("db/curated/harmonization/neon.yaml")
    ('mapping', 'harmonization_neon', 'db/curated/harmonization/neon.yaml')
    >>> target_for("db/imported/neon/neon_abby.yaml")
    ('record', 'imported_neon', 'db/imported/neon')
    >>> target_for("README.md")
    """
    parts = Path(path).parts
    stem = Path(path).stem
    if path == SCHEMA_TARGET:
        return "schema", stem, path
    if parts[:2] == ("db", "imported") and len(parts) > 2:
        return "record", f"imported_{parts[2]}", "/".join(parts[:3])
    if not path.endswith(".yaml"):
        return None
    if parts[:2] == ("db", "profiles"):
        return "record", f"profiles_{stem}", path
    if parts[:2] == ("db", "curated") and len(parts) == 4:
        layer = parts[2]
        slug = stem if layer == "sites" else f"{layer}_{stem}"
        return "mapping" if layer in MAPPING_LAYERS else "record", slug, path
    return None


@cache
def validator() -> Validator:
    return Validator(str(SCHEMA), validation_plugins=[JsonschemaValidationPlugin(closed=True)])


def schema_errors(record: object) -> list[str]:
    return [result.message for result in validator().validate(record, "HistoryRecord").results]


def file_errors(path: Path, history_dir: Path) -> list[str]:
    """Schema errors, or a record filed under a name or directory that is not its own."""
    record = yaml.safe_load(path.read_text())
    if errors := schema_errors(record):
        return errors
    target, session_id = record["target"], record["session"]["id"]
    expected = Path(KIND_DIRS[target["kind"]], target.get("slug", ""), f"{session_id}.yaml")
    actual = path.relative_to(history_dir)
    return [] if actual == expected else [f"{actual} should be {expected}"]


def link(kind: str, value: str) -> str:
    """A full URL for an issue or pull request number.

    >>> link("pull", "5")
    'https://github.com/bioepic-data/site-kb/pull/5'
    """
    return value if value.startswith("http") else f"{REPO_URL}/{kind}/{value.lstrip('#')}"


def uncovered(base: str) -> list[tuple[str, str]]:
    """Changed targets since base with no history record added for them."""
    diff = subprocess.run(
        ["git", "diff", "--name-status", "--no-renames", "-z", f"{base}...HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout.split("\0")
    changes = list(zip(diff[::2], diff[1::2]))
    recorded = {Path(path).parent.as_posix() for status, path in changes
                if status == "A" and path.startswith("history/")}
    targets = {target for _, path in changes if (target := target_for(path))}
    return sorted((path, f"history/{KIND_DIRS[kind]}/{slug}") for kind, slug, path in targets
                  if f"history/{KIND_DIRS[kind]}/{slug}" not in recorded)


@app.command()
def new(
    path: str = typer.Option(..., help="Repo-relative path of the target"),
    event: str = typer.Option(..., help="CREATE, EDIT, REVIEW, AUDIT, or GENERAL"),
    outcome: str = typer.Option(..., help="changed, no_change, needs_followup, or blocked"),
    summary: str = typer.Option(..., help="One scannable line"),
    details: str = typer.Option(PLACEHOLDER, help="What was done, evidence, validation, and what was left undone"),
    kind: Optional[str] = typer.Option(None, help="Target kind; derived for data and schema files"),
    slug: Optional[str] = typer.Option(None, help="Target slug; derived for data and schema files"),
    section: list[str] = typer.Option([], help="Part of the target touched; repeatable"),
    actor: str = typer.Option("claude-code", help="GitHub login or harness name"),
    actor_type: str = typer.Option("ai_agent", help="human, ai_agent, automation, or other"),
    model: Optional[str] = typer.Option(None, help="Model ID, e.g. claude-opus-5-6"),
    agent_tool: Optional[str] = typer.Option(None, help="Harness, e.g. claude-code"),
    issue: list[str] = typer.Option([], help="Issue number or URL; repeatable"),
    pr: list[str] = typer.Option([], help="Pull request number or URL; repeatable"),
    url: list[str] = typer.Option([], help="Other URL; repeatable"),
    timestamp: Optional[dt.datetime] = typer.Option(None, help="UTC session time, for backfilling; default now"),
    history_dir: Path = typer.Option(HISTORY_DIR),
    apply: bool = typer.Option(False, "--apply", help="Write the file; otherwise a dry run"),
):
    """Scaffold a history record."""
    derived = target_for(path)
    if derived:
        kind, slug, path = kind or derived[0], slug or derived[1], derived[2]
    if not kind or not slug:
        raise typer.BadParameter(f"--kind and --slug are required for {path}")
    if kind not in KIND_DIRS:
        raise typer.BadParameter(f"--kind must be one of {', '.join(KIND_DIRS)}")
    when = timestamp or dt.datetime.now(dt.timezone.utc)
    stamp = when.strftime("%Y-%m-%dT%H%M%SZ")
    name = agent_tool or actor
    short = hashlib.sha256("|".join([stamp, name, kind, slug, summary]).encode()).hexdigest()[:6]
    session_id = f"{stamp}-{name}-{short}"
    who = {"type": actor_type, "name": actor, "model": model, "agent_tool": agent_tool}
    links = {"issues": [link("issues", i) for i in issue], "prs": [link("pull", p) for p in pr], "urls": url}
    links = {key: values for key, values in links.items() if values}
    record = {
        "history_version": 1,
        "target": {"kind": kind, "slug": slug, "path": path},
        "session": {
            "id": session_id,
            "timestamp": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "actors": [{key: value for key, value in who.items() if value}],
        },
        **({"links": links} if links else {}),
        "events": [{"type": event, "outcome": outcome, **({"sections": section} if section else {}),
                    "summary": summary, "details": details}],
    }
    out = history_dir / KIND_DIRS[kind] / slug / f"{session_id}.yaml"
    text = yaml.safe_dump(record, sort_keys=False, allow_unicode=True, width=100)
    errors = schema_errors(record)
    for error in errors:
        typer.echo(f"ERROR: {error}", err=True)
    if not apply:
        typer.echo(f"{text}# dry run; would write {out}")
        return
    if errors:
        raise typer.Exit(1)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x") as stream:  # Never overwrites an existing record.
        stream.write(text)
    typer.echo(str(out))


@app.command()
def validate(history_dir: Path = typer.Argument(HISTORY_DIR, exists=True, file_okay=False)):
    """Validate every history record; any error fails."""
    paths = sorted(history_dir.rglob("*.yaml"))
    errors = [(path, error) for path in paths for error in file_errors(path, history_dir)]
    for path, error in errors:
        typer.echo(f"ERROR {path}: {error}", err=True)
    typer.echo(f"Checked {len(paths)} history records: {len(errors)} errors")
    if errors:
        raise typer.Exit(1)


@app.command()
def coverage(base: str = typer.Option("origin/main", help="Compare HEAD with its merge base with this ref")):
    """Warn about changed data or schema files with no new history record. Advisory: never fails."""
    missing = uncovered(base)
    for path, directory in missing:
        typer.echo(f"::warning file={path}::No new history record under {directory}/. Add one with just new-history.")
    typer.echo(f"{len(missing)} changed targets have no new history record")


if __name__ == "__main__":
    app()

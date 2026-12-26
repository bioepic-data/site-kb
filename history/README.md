# Curation history

One YAML record per curation session per target, written once and never
edited. A session is one round of work, usually one pull request. This follows
the [mechmaker](https://github.com/monarch-initiative/mechmaker) convention,
and `src/site_kb/schema/history.yaml` is mechmaker's schema, byte for byte.

```
history/<kind-dir>/<slug>/<TIMESTAMP>-<actor>-<shortid>.yaml
```

Every session gets its own files, so parallel branches never conflict.

Scaffold, never hand-write. Without `--apply` this is a dry run:

```bash
just new-history --path db/curated/harmonization/neon.yaml --event EDIT --outcome changed \
  --summary "One scannable line" \
  --details "What was done, which sources, how it was validated, what was left undone." \
  --agent-tool claude-code --model <model-id> --pr 12 --apply
just validate-history          # schema, filename and directory; a hard check in CI
just check-history-coverage    # changed targets with no new record; CI only warns
```

The kind and slug follow from the path:

| Path | Kind | Slug |
| --- | --- | --- |
| `db/curated/sites/<stem>.yaml` | `record` | `<stem>` |
| `db/curated/variables/`, `db/curated/overrides/` | `record` | `<layer>_<stem>` |
| `db/profiles/<stem>.yaml` | `record` | `profiles_<stem>` |
| `db/imported/<source>/` (the whole import) | `record` | `imported_<source>` |
| `db/curated/harmonization/`, `variable_mappings/`, `classification_mappings/`, `sample_links/` | `mapping` | `<layer>_<stem>` |
| `src/site_kb/schema/site_kb.yaml` | `schema` | `site_kb` |
| Anything else | give `--kind` | give `--slug` |

Outcomes are `changed`, `no_change`, `needs_followup` and `blocked`. A review
that changed nothing is `no_change`, and is still worth a record. Corrections
go in a new record that names the old one.

## Backfilled records

Records for work before 2026-12-23 were written on that date from commits, pull
requests and `docs/research/`, and say so in `details`. They cover the main
targets of each round, not every file it touched. Their timestamp is the round's
first commit. Commits that name no agent are attributed to their Git author.

# Aligning site-kb with mechmaker

Reviewed 2026-12-23 against [mechmaker](https://github.com/monarch-initiative/mechmaker)
commit `6fb92cb`: its README, `docs/design.md`, the Copier template and skills,
and the generated example `example/datmech`.

**Recommendation:** adopt mechmaker's conventions one at a time. Do not
regenerate site-kb from its template. A Mech has one record class, one file per
record, and mostly hand-curated claims. Site-kb assembles about 2,300 sites from
API imports, crosswalks and overrides, so the template's record layout, record
tools and browser do not fit. Its checks and working practices do.

## History track (added with this report)

In a Mech, each curation session adds one YAML file per target to `history/`,
and no file is ever edited. A session is a round of work, not a pull request.
CI fails on an invalid record and only warns when a changed record has no
history. The records say who did the work (person, agent, model), what changed,
on what evidence, and what was left undone.

Site-kb now does the same, with mechmaker's schema unchanged. It differs in
three ways:

- **Targets come from the path.** A Mech has one kind of record. Here file names
  repeat across layers (`neon.yaml` is in two), so slugs carry the layer name.
  An import is one target per source, so a refresh needs one record, not 1,399.
- **Records also link to commits**, and can be backdated for backfilling.
- **There is no per-record `curation_history` list.** Mechs keep one inside each
  record as well. Site records are assembled from several files, so it would
  have no clear home.

## Ranked options

| Rank | Option | Today | Effort | Worth doing? |
| --- | --- | --- | --- | --- |
| 1 | Checked quotes on relations and mappings | Done for relations and mappings | Medium | Yes, first |
| 2 | One `just qc` gate that CI runs | Partly matches | Small | Yes |
| 3 | Ontology roots for term fields | Partly matches | Small | Yes |
| 4 | Curation skills in the repository | Missing | Medium | Yes |
| 5 | Structured open questions | Missing | Medium | Yes, after 1 |
| 6 | Pull request scope check | Missing | Small | Yes, as a warning |
| 7 | MechRegistry entry | Missing | Small | Project lead's decision |
| 8 | Weekly sweep of live sources | Missing | Small | Later |
| 9 | Exports, starting with SSSOM | Missing | Medium | When someone needs one |
| 10 | Review status on curated files | Missing | Medium | Not now |
| 11 | Agent workflows on GitHub | Missing | Large | Not now |
| 12 | mechmaker's record browser, layout or template | Differs by design | Large | No |

### 1. Checked quotes on relations and mappings

**Done 2026-12-24** for site relations and for variable and classification mappings; see
"Reference validation" in the README. Cluster members keep plain URLs, since registries
assert them by ID. Wastewater site claims are still unquoted. The text below is the
original assessment.

Mechs require a verbatim quote for each claim and check it against the cached
source. Site-kb has the same validator and cache, but only `SiteEvidence` has a
quotation field, and only five quotations are checked, all for NGEE Tropics
coordinates. Relations, cluster members and mappings carry bare URLs. The
18 quotes behind the links in PR 6 sit in free-text notes that CI cannot check.
The wastewater records also have no quotations.

To align: give `SiteRelationAssertion`, `SiteMember` and the mapping classes an
evidence item with a URL and a quotation, reusing the existing validator
annotations. Run the validator on the curated files as well as the assembled
collection. Move PR 6's quotes into the new field, then the wastewater claims.
Links a registry asserts by ID, such as NEON's DEIMS IDs, need no quote.

### 2. One gate

Mechs define passing once, as `just qc`, and CI runs that recipe. Here CI repeats
the commands by hand and has drifted: `just validate-db` checks the
classification and harmonization files against the schema and CI does not;
`just validate-terms` checks terms in the classification file and CI does not.
CI also installs unpinned packages with pip, and `uv.lock` is Git-ignored.

To align: add `just qc`, call it from CI through `uv`, and commit `uv.lock`.
Splitting tests, validation and rendering into parallel jobs would also help:
the PR 6 run took 30 minutes, 15 of them tests.

### 3. Ontology roots for term fields

Both projects check that each term exists and has its real label. Mechs also
check that it falls under a chosen root. Site-kb's binding is open, so any real
term passes as a `site_type`, even a soil or a chemical.

To align: replace the open binding on `site_type`, `ecosystem_terms` and
`land_cover_terms` with dynamic enums rooted in ENVO, after checking the roots
against the terms already in use.

### 4. Curation skills

Mechs ship skills for curating, reviewing, grounding terms, quoting evidence and
extending the schema. Here that knowledge is spread over AGENTS.md, a long README
and the research notes.

To align: write three or four short skills in `.claude/skills/`: curate a site,
link sites, map variables, refresh an import. mechmaker's evidence and term
skills are a useful base, but the commands and record shapes differ.

### 5. Structured open questions

Mechs keep knowledge gaps, disputes and to-dos as `Discussion` items from a
shared schema module, `mech_shared.yaml`. Here they are prose in
`docs/research/`: for example, the 19 towers held in PR 6 and the DEIMS geometry
problems. As data they could be listed, shown in the browser and closed.

### 6. Pull request scope check

Mech CI fails a curation pull request that also changes code, unless it has a
`scope-override` label. Here new sources usually need schema or importer changes
too, as in PRs 1, 2, 3 and 5, so a hard failure would mostly be overridden. A warning
that names the files outside `db/`, `history/`, `references_cache/` and `docs/`
is enough.

### 7. MechRegistry entry

Site-kb is not in [MechRegistry](https://github.com/monarch-initiative/mechregistry).
The registry already lists projects not built from the template, such as
KG-Registry, so an entry looks feasible: one Markdown file, checked with the
registry's own tool. HabitatMech and EcoMech are the closest neighbors, covering
microbial habitats and ecosystem processes. Listing is public and says site-kb
is a Mech, so it is the project lead's decision.

### 8. Weekly sweep

Mechs recheck every term and quote against live services each week. Site-kb pins
its main ontologies and trusts cached quotes, so a sweep would find little there.
A scheduled comparison with NEON, DEIMS and AmeriFlux would find more.

### 9. Exports

Mechs can export JSON, RDF, tables, knowledge graph files and SSSOM. Site-kb
publishes a browser with JSON data. The BERVO crosswalks already hold most of
what SSSOM needs, so that export would be the easiest and most reusable.

### 10. Review status

Mech records move from `DRAFT` to `PROPOSED` to `REVIEWED`, and only a person can
set the last. Site-kb's `status` field already means whether a site operates,
and most records are imports, so this would need a new field on curated files only.
Pull request review and `history/` cover the need for now.

### 11. Agent workflows

mechmaker offers scheduled agents that triage, review and curate. They need
secrets, a GitHub App and a trusted `just qc`. Reconsider after options 1, 2
and 4.

### 12. Browser, layout and template

Site-kb's browser already handles merged records, redirects, related sites and
variables, which mechmaker's does not. Its layers keep refreshes from
overwriting curation. Replacing either would lose function. Curated files that
hold several sites could be split one per site, but nothing now depends on it.

## Already matching

- A LinkML schema that rejects unknown fields.
- Terms checked for existence and label, including in nested mappings.
- Fetched source text committed in `references_cache/`, never written by hand.
- `just` recipes as the main interface, and pytest tests.
- Changes made through pull requests, and a site published from `main`.

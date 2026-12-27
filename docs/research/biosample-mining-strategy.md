# Mining NCBI BioSamples for sites

Reviewed 2026-12-24 as a strategy and a feasibility probe. The recommended choices
were approved and piloted on 2026-12-26; see [Pilot results](#pilot-results).

**Recommendation:** build it, linking sites to BioProjects rather than to
individual samples. Match coordinates in bulk, require a second signal (the site's
name in the record) before accepting a link without review, and send the rest to a
curator. Skip anything NMDC or GOLD already describes, except to reuse their IDs.

## What the probe found

- **Reading everything is cheap.** All 37.9 million BioSamples with sequencing runs
  were reduced to one row each in 4 minutes on a laptop, from a free public mirror.
- **There is a lot to link.** About 119,000 field samples lie within 1 km of 817
  site-kb sites, and 362,000 within 5 km of 1,440 sites. Site-kb has 2,257 sites with
  coordinates.
- **Little of it is in NMDC or GOLD.** Together they hold 5% of the field samples
  within 5 km of a site (19,295 of 361,932).
- **Coordinates alone are not enough.** In a hand-checked sample, 20% of matches
  within 1 km were wrong, and 50% of those at 1–5 km.
- **Many coordinates are wrong in one repeatable way.** Submitters type degrees and
  minutes as decimals. This explains about two thirds of the probe samples that name
  a site but plot more than 10 km from it.

## How BioSamples record location

Counts are for the 37,946,211 BioSamples with SRA runs, unless noted.

| Signal | Samples | Use |
| --- | --- | --- |
| `lat_lon` attribute present | 11,806,120 (31%) | Often holds "missing" or "not applicable" |
| Usable point, including separate latitude and longitude fields | 8,520,308 (22%) | Main matching signal |
| `geo_loc_name` | 22,520,799 (59%) | 36% of these give only a country |
| Any environmental triad field | 5,180,122 (14%) | Only 22% of these contain an ENVO ID; the rest is free text |
| MIxS soil / water / sediment / wastewater package | 405,092 / 270,325 / 76,081 / 61,403 | Filter for field samples; many use a generic package instead |

- **Site names have no field of their own.** They turn up in `geo_loc_name`,
  `isolation_source`, sample names, titles, and custom attributes such as `location`
  or `site`. NEON samples may carry only a code: `USA:BART`, `USA:ONAQ`.
- **BioProject** is linked for 43.7 million of all 62.3 million BioSamples. Its title
  often names a site that the samples do not.
- **Precision varies.** Of usable points, 8% have at most one decimal (roughly 10 km
  or worse) and 32% have two (roughly 1 km).

## Access

| Route | Holds | Notes |
| --- | --- | --- |
| [SRA metadata parquet](https://sra-pub-metadata-us-east-1.s3.amazonaws.com/?list-type=2&prefix=sra/metadata/) on S3 | 37.9M samples with runs, all attributes | 14.4 GB in 30 files, dated the day of the probe. No login. DuckDB reads only the columns needed. **Use this first.** |
| BigQuery `nih-sra-datastore.sra.metadata` | Same data | Needs a Google account. A dry run accepted the query; not used. |
| [`biosample_set.xml.gz`](https://ftp.ncbi.nlm.nih.gov/biosample/) | All 62.3M samples, with titles | 5.1 GB compressed, dated the day before. Adds 2.27M samples with `lat_lon` but no runs. |
| E-utilities | All samples and BioProjects | 3 requests a second, 10 with a key. **Cannot search coordinates.** Good for names, titles and fetching evidence. |
| [external-metadata-awareness](https://github.com/microbiomedata/external-metadata-awareness) | Full dump in MongoDB, with triad annotation | Its docs report 10.5 hours to load 51.7M samples, plus flattening. Reuse its triad work; matching does not need it. |

The mirror omits sample titles and BioProject text. For "Harvard Forest" it finds
1,992 samples, against 2,478 with runs in Entrez and 3,064 in all.

## Probe results

Thirteen records from NEON, LTER, AmeriFlux and wastewater plants. "Near" means
within 5 km of the point or inside the bounding box.

| Site record | In box | ≤1 km | ≤5 km | Named | Named and near | Named, no point | Named, >10 km off | …fixed by minutes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| NEON Bartlett | 234 | 30 | 247 | 56 | 55 | 1 | 0 | 0 |
| NEON Harvard Forest | 1,275 | 711 | 2,391 | 1,992 | 848 | 204 | 839 | 737 |
| NEON Konza | 3,480 | 72 | 3,480 | 2,216 | 1,547 | 25 | 639 | 623 |
| NEON Niwot Ridge | 712 | 296 | 1,286 | 628 | 412 | 213 | 1 | 0 |
| NEON Toolik | 6,263 | 166 | 311 | 2,355 | 1,484 | 473 | 374 | 144 |
| LTER H.J. Andrews | 1,719 | 252 | 1,010 | 761 | 669 | 1 | 29 | 0 |
| LTER Hubbard Brook | no box | 0 | 66 | 2,124 | 64 | 2,015 | 0 | 0 |
| LTER Cedar Creek | no box | 0 | 2,284 | 3,190 | 1,474 | 95 | 418 | 32 |
| AmeriFlux US-Ha1 | no box | 697 | 1,950 | 1,985 | 846 | 204 | 842 | 737 |
| AmeriFlux US-NR1 | no box | 334 | 804 | 610 | 406 | 195 | 1 | 0 |
| AmeriFlux US-WCr | no box | 1 | 55 | 322 | 1 | 295 | 26 | 0 |
| Aalborg West wastewater plant | no box | 2,082 | 2,303 | 867 | 855 | 0 | 12 | 0 |
| Robert O. Pickard wastewater plant | no point | – | – | 42 | – | 41 | 1 | – |

Counting each sample once, 27,327 were candidates: 7,411 matched on both name and
place, 7,142 on name only, and 12,774 on place only. Neither signal is enough alone.
NMDC or GOLD already held 3,461 (13%).

### BioProject

Searching BioProject text for the site names found 1,103 projects, 806 of them with
samples in the mirror. Spreading each match to every sample in its project adds 6,416
samples that neither name nor place had found, but 4,188 of those come from Aalborg
projects that sampled many Danish plants. One North American fungal project,
PRJNA1327291, falls within 5 km of 30 site-kb sites.

The reverse also happens. JGI often registers one BioProject per sample, so 610
projects at Harvard Forest hold only 1,791 samples. Counting projects therefore
overstates how many studies used a site.

### Hand-checked precision

I drew 120 random site–BioProject pairs from all 2,257 sites and judged each from
its place text, sample name and BioProject title. One reader judged each pair once.
Labels are in [`biosample-probe-labels.tsv`](biosample-probe-labels.tsv).

| Distance | Supported by text | Plausible, unconfirmed | Wrong |
| --- | --- | --- | --- |
| Up to 1 km | 29 | 19 | 12 (20%) |
| 1–5 km | 19 | 11 | 30 (50%) |

With 60 pairs per row, the true error rates could be about 12–32% and 38–62%.

### What goes wrong

| Problem | Example | Response |
| --- | --- | --- |
| Degrees and minutes typed as decimals | Konza at `39.05 N 96.35 W`, meaning 39°05′ N 96°35′ W | Re-read as minutes only when the record also names the site; keep the original value |
| Lab, greenhouse or culture samples at a campus | Leaf-cutter ant cultures 0.7 km from the Lake Mendota site | Exclude culture, greenhouse, bioreactor and synthetic samples |
| Default coordinates | One point holds 1,489 samples from 983 projects | Never accept heavily shared points on distance alone |
| Same name, different place | "Willow Creek" in Wisconsin, California, Alaska and Alberta; "Pickard" matched Pickardville and a collector | Require country and state to agree |
| Neighbouring sites | Trout Bog samples matched South Sparkling Bog, 4.5 km away | Prefer the named site; use the smallest distance only as a tie-break |
| Overlapping records | Harvard Forest is a tower, a NEON site and an LTER site. 29% of near samples are within 5 km of two or more records | Link to the most specific supported site; let `PART_OF` carry it upward |
| Name variants | `Aalborg W`, `AalborgWest`, `Aalborg_west` | Curate an alias list for matching |
| Neighbouring plots outside the boundary | NEON's own Harvard Forest samples include plots 17 km from the tower | Keep as tier B; do not reject on distance |
| Site point is off-centre | Hubbard Brook and Cedar Creek have no samples within 1 km | Get boundaries for large sites before tuning distances |

## Proposed strategy

### 1. Find candidates

1. **Filter** to field samples by package and organism, dropping human, animal-gut,
   clinical and lab material. Keep wastewater.
2. **Match by place** against the site's boundary, or its point when it has none.
   Set the radius by site type: 1 km for towers and treatment plants, 5 km for large
   reserves without a boundary. Use the source polygon where one exists; a box is
   only a first pass.
3. **Match by name** on names, aliases and network codes, in all attributes and in
   BioProject titles. Accept short codes only in recognised patterns, such as `BART_001`
   or `USA:BART`; `TOOL` alone matches 108,832 records.
4. **Use BioProject as a hint.** It can raise a sample's score or suggest a project to
   review. It never assigns a site to every sample in the project.

### 2. Score

Use named tiers rather than a numeric score, so a reviewer can see why a link exists.

| Tier | Rule | Action |
| --- | --- | --- |
| A | In the boundary or radius, and the text names the site, and country and state agree | Accept, with a random spot check |
| B | Names the site; point missing, outside the boundary, or right only when read as minutes | Review once per project |
| C | In the boundary or radius; nothing names the site or contradicts it | Review once per project |
| X | Lab material, a conflicting place name, or a default coordinate | Reject, and keep the reason |

The 7,411 samples matched on both signals approximate tier A for the probe sites. Its
precision has not been measured; do that in the pilot before accepting anything
automatically.

### 3. Record links with evidence

One link joins **one site and one BioProject**, with a sample count, date range,
tier, match methods and one or two example accessions. JGI's one-sample projects are
grouped by GOLD study.

```yaml
# Illustrative: not in the schema yet
- site: site_kb:wwtp-aalborg-west
  bioproject: PRJNA946374
  tier: A
  matched_by: [PLACE, NAME]
  example_samples: [SAMN33821386]
  evidence:
    - reference: url:https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi?db=biosample&id=SAMN33821386&retmode=xml
      supports: SUPPORT
      snippet: "Denmark:Aalborg West"
```

- **The attribute value is the quote.** This follows the `EvidenceItem` shape in PR 8.
  Where place is the only support, quote the `lat_lon` value and store the distance
  as a computed field, not as something the source says.
- **Checking works today.** `linkml-reference-validator` accepted this quote and rejected
  an altered one. A cached sample is about 3 KB. Its built-in `BIOSAMPLE:` prefix failed on a parsing
  error, so use the URL until that is fixed.
- **Files follow the existing layers:** candidates in `db/staged/biosample/` (not
  committed), accepted links in `db/curated/sample_links/`, and a history record per
  round. The BioSample rows themselves stay out of the repository.
- **Samples do not describe the site.** ENVO triads describe samples, and assays are
  not site measurements. Neither should fill `ecosystem_terms` or `variables`.

### 4. Find sites that site-kb lacks

Three quarters of field samples (3,015,490 of 4,031,887) match no site. Grouped into
squares of about 5 km, 8,782 squares hold at least 20 samples from three projects and
two submitting centres. Density alone is a poor guide: the busiest are in Guangzhou,
Shanghai, Hangzhou, Chengdu and Beijing.

Adding a station or reserve name cuts this to **118 squares**, a list a curator can
read. It includes Bodega Marine Reserve, McLaughlin Natural Reserve, Sedgwick Reserve
and the Angelo Coast Range Reserve in California, none of which is in site-kb. Another
289 squares are mostly wastewater or sludge.

Check each candidate by name first. Some are known sites plotted wrongly: Toolik and
H.J. Andrews both appear in the list. A new site needs an independent source, such as
the station's own page, for its name and location. A cluster is a lead, not evidence.

### 5. Work with NMDC and GOLD

| Source | Size | Site information |
| --- | --- | --- |
| NMDC | 27,473 biosamples; 18,875 distinct NCBI accessions | 416 samples point to a field research site. All 110 of those sites have names like poplar plot codes, not stations. |
| GOLD public export | 248,209 biosamples; 219,426 link to NCBI | Curated coordinates and a free-text collection site; no site identifier |

- **Match on accession first.** If a sample is in either, use its curated coordinates
  and names, and cite its ID. Do not harmonize it again.
- **NMDC now imports from NCBI too,** so check it at each refresh.
- **Do not copy triads, ecosystem paths or sample metadata.** Site-kb adds the one
  thing neither has: a link from a sample or project to a registered site.
- **Offer links back.** Site-kb IDs could fill the gap in NMDC's field research sites.

### 6. Scale and refresh

- **Quarterly:** read the SRA mirror, compare with the last run, and review only new
  site–project pairs. The scan takes minutes. Review is the limit: 6,456 pairs lie
  within 1 km and 24,046 within 5 km, before grouping JGI projects.
- **Yearly:** read the full dump for samples without runs.
- **On demand:** use E-utilities to fetch evidence for accepted links only.
- **Keep rejections,** so they are not proposed again.

### Skip

- Clinical, human and animal-gut samples, and SARS-CoV-2 other than wastewater.
- Points with one decimal or fewer, unless the record names the site.
- `geo_loc_name` that gives only a country.
- Importing BioSamples as records, or loading the full dump into a database.
- Correcting coordinates in NCBI. Record the reading we used.

## Suggested pilot

1. NEON's 81 sites and the curated wastewater plants. Both have distinctive names or
   exact points, and NEON has boundaries and codes.
2. Hand-check 100 tier A links. Accept the tier automatically only if at least 95 are
   right.
3. Then LTER and AmeriFlux, once large LTER sites have boundaries.
4. Review the 118 named-station squares as a separate new-site round.

## Decisions needed

1. **Unit of a link:** site to BioProject (recommended), or site to each sample? The
   second gives exact lists, but hundreds of thousands of rows.
2. **Automatic acceptance:** may tier A go in without review once the pilot reaches
   95%, or should a person approve every link?
3. **Schema:** add a sample-link class (recommended), or extend `Site.datasets`, which
   has no place for a tier or a quote?
4. **New sites:** may site-kb add stations that belong to no network, such as Bodega
   or Angelo? If so, is a station web page enough evidence?
5. **NMDC:** should we propose site-kb IDs for their field research sites before we
   build, so the two efforts agree?

## Limits

- The mirror covers only BioSamples with runs, and lacks titles.
- "Field samples" are those whose organism is a metagenome and is not obviously a host
  or gut sample. This misses isolates, plants and animals collected at sites.
- Name patterns were written for these 13 sites and are not a recall measurement.
- Shared attribute text was searched only for the probe names.

## Reproduce

[`biosample_probe.py`](biosample_probe.py) runs alone with `uv` and caches under
`.cache/biosample/`. The mirror changes daily, so counts will drift.

```bash
uv run docs/research/biosample_probe.py extract    # 4 minutes, about 6 GB read
just build-db
uv run docs/research/biosample_probe.py sites
uv run docs/research/biosample_probe.py measure    # 1 minute
uv run docs/research/biosample_probe.py clusters
uv run docs/research/biosample_probe.py overlap nmdc.txt gold.txt
```

The two overlap files are lists of NCBI accessions, from the
[NMDC API](https://api.microbiomedata.org/nmdcschema/biosample_set)
(`insdc_biosample_identifiers`) and the project sheet of the
[GOLD export](https://gold.jgi.doe.gov/download?mode=site_excel). The BioProject and
package counts came from separate one-off queries and are not in the script.

## Pilot results

Run 2026-12-26 on all 1,399 NEON and DEIMS/LTER sites, against 6,669,078 field
samples in that day's mirror.

**The location-and-name rule is precise enough to accept links unread: 149 of 150
were right (99.3%, 95% confidence interval 96.3–99.9%).** It finds only about one in
five of the true links; most of the rest never name the site.

| Accepted links | |
| --- | --- |
| Links | 456, at 142 sites (76 of the 81 NEON sites, 66 others) |
| BioProjects | 755; 31 links group single-sample projects under a GOLD study |
| Samples counted | 23,614 |
| Already in NMDC / GOLD | 1,599 / 727 samples, on 87 links |
| Read by hand / accepted by rule | 289 / 167 |

They are in `db/curated/sample_links/neon_deims.yaml`. Each has a quote for the name
and one for the coordinates, checked against the cached NCBI record. One link was read
and rejected, and is kept so that it is not proposed again.

### How precision was measured

I tuned the rule on about 120 links, froze it, then labelled random links it had not
been tuned on, reading each full BioSample record and project title. "Right" means the
samples came from the place the site record describes. Unclear counts as not right.

| Round | Rule | Right | Wrong | Unclear | Precision |
| --- | --- | --- | --- | --- | --- |
| 1 | Bounding box | 141 | 6 | 3 | 94.0% |
| 2 | Real boundary; region names dropped | 149 | 1 | 0 | 99.3% |

Round 1 missed the 95% bar. Four errors were in Oak Ridge, Tennessee: inside the
site's box, but outside its boundary. Two were on Jeju, where the text named a whole
island and the site is one forest. The rule changed, so round 2 used new links. Its one
error is oak grown in an indoor facility at Bad Lauchstädt.

Many links are easy cases: series that sample NEON sites by name. Without those, round 2
was 88 of 89.

### What is held, and recall

| Held because | Groups | Truly from the site, of those read | Estimated missed links |
| --- | --- | --- | --- |
| Right place, no name in the text | 3,870 | 18 of 40 | 1,742 |
| Named, but plots elsewhere | 311 | 18 of 40 | 140 |
| Lab, culture, sewage or food material | 449 | 3 of 40 | 34 |
| Named, no coordinates | 59 | 21 of 40 | 31 |
| Named, right if decimals are minutes | 30 | 14 of 15 | 28 |
| Near, but outside the boundary | 799 | 1 of 40 | 20 |
| Another country, state, NEON plot or habitat | 151 | 1 of 40 | 4 |

This puts recall near 19%. It is a rough figure: the first row dominates it and rests on
40 labels (31–60% true). It leaves out samples of isolates, plants and animals, samples
without sequencing runs, and the 130 sites below.

### What failed

- **Very large sites.** 130 sites have boxes over 2,500 km², such as the Mediterranean.
  Being inside one says little, so they get no links.
- **Sites named after towns**, such as Davos, have no name distinctive enough to match.
- **Parks larger than their site.** Yellowstone's hot springs name the park but are far
  from the NEON site, and are held.
- **Two records for one place.** Text naming "Harvard Forest" could mean the LTER or the
  NEON site. NEON samples go to the NEON site; others go to the longest matching name,
  then the nearest site.
- **Accessions in NCBI fetch URLs.** NCBI's `efetch` keeps only the digits, so
  `SAMEA…`, `SAMD…` and `PRJEB…` accessions return another record or none. The probe
  missed this because it tested only `SAMN…`. Links now cite NCBI's own numeric ID, and
  `just validate-quotes` fails if a cited record is not the linked sample or project.

### Limits

- One reader, an AI agent that also wrote the rule, made every label once. A second
  reader should check a sample, starting with
  [round 2](biosample-pilot-labels-2.tsv). [Round 1](biosample-pilot-labels-1.tsv) is
  kept as well.
- `sample_count` covers samples that are both located at and named for the site. A few
  include laboratory incubations of the site's soil; the notes say so where seen.
- As agreed, no new stations were added, and the 118 named clusters stay a list of leads.
  NMDC was not contacted; its overlap is only counted.

### Next

1. Accept the "decimals are minutes" group after reading all 30: 14 of 15 were right.
2. Look for site names in paper abstracts linked from BioProjects. That could recover
   some of the 1,742 links whose records never name the site.
3. Extend to AmeriFlux and wastewater plants, with a new labelled sample for each.

## Project-specific recipes. Imported by the main justfile.

# Assemble imported records and curated additions/overrides
build-db:
  uv run python -m site_kb.scripts.build_db

# Build and preview the static database browser
preview PORT="8879": site
  uv run python -m http.server {{PORT}} --bind 127.0.0.1 --directory site

# Rebuild and validate all assembled site YAML files against the schema
validate-db: build-db
  @for f in db/profiles/*.yaml; do \
    [ -f "$f" ] || continue; \
    uv run linkml-validate -s src/site_kb/schema/site_kb.yaml -C MeasurementProfileCollection "$f" || exit 1; \
  done
  @for f in db/curated/variable_mappings/*.yaml; do \
    [ -f "$f" ] || continue; \
    uv run linkml-validate -s src/site_kb/schema/site_kb.yaml -C VariableMappingCollection "$f" || exit 1; \
  done
  @for f in db/curated/classification_mappings/*.yaml; do \
    [ -f "$f" ] || continue; \
    uv run linkml-validate -s src/site_kb/schema/site_kb.yaml -C ClassificationMappingCollection "$f" || exit 1; \
  done
  @for f in db/curated/harmonization/*.yaml; do \
    [ -f "$f" ] || continue; \
    uv run linkml-validate -s src/site_kb/schema/site_kb.yaml -C SiteHarmonizationCollection "$f" || exit 1; \
  done
  @for f in db/curated/sample_links/*.yaml; do \
    [ -f "$f" ] || continue; \
    uv run linkml-validate -s src/site_kb/schema/site_kb.yaml -C SiteSampleLinkCollection "$f" || exit 1; \
  done
  @for f in db/sites/*.yaml; do \
    echo "Validating $f..."; \
    uv run linkml-validate -s src/site_kb/schema/site_kb.yaml -C SiteCollection "$f" || exit 1; \
  done

# Validate a single site file
validate-site FILE:
  uv run linkml-validate -s src/site_kb/schema/site_kb.yaml -C SiteCollection {{FILE}}

# Validate ontology term IDs and labels in the schema
prepare-term-sources:
  uv run python -m site_kb.scripts.prepare_term_sources

validate-terms-schema *ARGS: prepare-term-sources
  uv run linkml-term-validator validate-schema src/site_kb/schema/site_kb.yaml -c conf/oak_config.yaml {{ARGS}}

# Validate ontology term IDs and labels in all site data files
validate-terms-data *ARGS: build-db prepare-term-sources
  @for f in db/profiles/*.yaml; do \
    [ -f "$f" ] || continue; \
    uv run linkml-term-validator validate-data "$f" -s src/site_kb/schema/site_kb.yaml -t MeasurementProfileCollection -c conf/oak_config.yaml {{ARGS}} || exit 1; \
  done
  @for f in db/curated/variable_mappings/*.yaml; do \
    [ -f "$f" ] || continue; \
    uv run linkml-term-validator validate-data "$f" -s src/site_kb/schema/site_kb.yaml -t VariableMappingCollection -c conf/oak_config.yaml {{ARGS}} || exit 1; \
  done
  @for f in db/curated/classification_mappings/*.yaml; do \
    [ -f "$f" ] || continue; \
    uv run linkml-term-validator validate-data "$f" -s src/site_kb/schema/site_kb.yaml -t ClassificationMappingCollection -c conf/oak_config.yaml {{ARGS}} || exit 1; \
  done
  @for f in db/sites/*.yaml; do \
    echo "Validating terms in $f..."; \
    uv run linkml-term-validator validate-data "$f" -s src/site_kb/schema/site_kb.yaml -t SiteCollection -c conf/oak_config.yaml {{ARGS}} || exit 1; \
  done

# Validate both schema and data terms
validate-terms *ARGS:
  just validate-terms-schema {{ARGS}}
  just validate-terms-data {{ARGS}}

# Check every quote in the curated files against its cached source; offline, no assembly
validate-quotes:
  uv run python -m site_kb.scripts.check_evidence

# Validate quoted evidence in the curated files and in the assembled database
validate-references: validate-quotes build-db
  uv run linkml-reference-validator validate data db/sites/sites.yaml --schema src/site_kb/schema/site_kb.yaml --target-class SiteCollection --config .linkml-reference-validator.yaml --no-full-text

# Fetch a reference for review; --no-cache explicitly refreshes it
fetch-reference REF *ARGS:
  uv run linkml-reference-validator lookup '{{REF}}' --config .linkml-reference-validator.yaml {{ARGS}}

# Fetch sites from DEIMS API and write to db/imported/deims/
fetch-deims *ARGS:
  uv run python -m site_kb.scripts.fetch_deims {{ARGS}}

# Fetch sites from NEON API and write to db/imported/neon/
fetch-neon *ARGS:
  uv run python -m site_kb.scripts.fetch_neon {{ARGS}}

# Fetch public AmeriFlux site metadata, preserving source snapshots
fetch-ameriflux *ARGS:
  uv run python -m site_kb.scripts.fetch_ameriflux {{ARGS}}

# Import site-reported fluxes and current published BASE variables and coverage
fetch-ameriflux-variables *ARGS:
  uv run python -m site_kb.scripts.fetch_ameriflux_variables {{ARGS}}

# Stage local BADM/BIF groups for review; does not populate site measurements
stage-ameriflux-bif *ARGS:
  uv run python -m site_kb.scripts.parse_ameriflux_bif {{ARGS}}

# Write source-asserted site clusters and relations not yet curated, for review
propose-site-links *ARGS:
  uv run python -m site_kb.scripts.propose_site_links {{ARGS}}

# Read all field BioSamples from the public SRA mirror (about 7 GB) and list those in NMDC and GOLD
fetch-biosamples *ARGS:
  uv run python -m site_kb.scripts.biosample_extract {{ARGS}}
  uv run python -m site_kb.scripts.biosample_overlap

# Match cached BioSamples to sites, writing links and held groups to db/staged/biosample/
propose-sample-links *ARGS: build-db
  uv run python -m site_kb.scripts.biosample_links propose {{ARGS}}

# Draw a random sample of links and held groups for a reader to label
draw-sample-links *ARGS:
  uv run python -m site_kb.scripts.biosample_links draw {{ARGS}}

# Precision and estimated recall from a labelled sample
evaluate-sample-links LABELS:
  uv run python -m site_kb.scripts.biosample_links evaluate {{LABELS}}

# Cache the cited BioSample records, then write curated links
publish-sample-links *ARGS:
  uv run python -m site_kb.scripts.biosample_links fetch-evidence
  uv run python -m site_kb.scripts.biosample_links publish {{ARGS}}

# Scaffold a curation history record; dry run unless --apply
[positional-arguments]
new-history *ARGS:
  uv run python -m site_kb.scripts.history new "$@"

# Validate every curation history record
validate-history:
  uv run python -m site_kb.scripts.history validate

# Warn about changed data or schema files with no new history record
check-history-coverage BASE="origin/main":
  uv run python -m site_kb.scripts.history coverage --base {{BASE}}

# Fetch from all sources
fetch-all:
  just fetch-deims
  just fetch-neon
  just fetch-ameriflux
  just fetch-ameriflux-variables --refresh

# Run all validations
validate-all: validate-history validate-db validate-terms validate-references

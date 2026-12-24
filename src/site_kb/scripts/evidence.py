"""Evidence items on site relations and mappings: shape, links, and assembled form."""

import re

LINKS = {
    "url": "{}",
    "PMID": "https://pubmed.ncbi.nlm.nih.gov/{}/",
    "DOI": "https://doi.org/{}",
    "NEON_PRODUCT": "https://data.neonscience.org/data-products/{}",
    "NEON_PRODUCT_ABSTRACT": "https://data.neonscience.org/data-products/{}",
    "NEON_PRODUCT_DESIGN": "https://data.neonscience.org/data-products/{}",
    "ENVO": "http://purl.obolibrary.org/obo/ENVO_{}",
    "ENVTHES": "http://vocabs.lter-europe.net/EnvThes/{}",
}
DEIMS_SNAPSHOT = re.compile(r"file:db/raw/deims/([0-9a-f-]+)\.json")


def valid_items(evidence) -> bool:
    """A nonempty list of evidence items; full LinkML validation runs in validate-db.

    >>> valid_items([{"reference": "PMID:1", "supports": "SUPPORT"}])
    True
    >>> valid_items([]), valid_items(["https://example.org"])
    (False, False)
    """
    return isinstance(evidence, list) and bool(evidence) and all(
        isinstance(e, dict) and isinstance(e.get("reference"), str) and e.get("supports") for e in evidence)


def without_quotes(evidence: list[dict]) -> list[dict]:
    """References only: assembly repeats each mapping at every site that uses it.

    >>> without_quotes([{"reference": "PMID:1", "supports": "SUPPORT", "snippet": "Quoted."}])
    [{'reference': 'PMID:1', 'supports': 'SUPPORT'}]
    """
    return [{"reference": e["reference"], "supports": e["supports"]} for e in evidence]


def reference_url(reference: str) -> str:
    """The page a reader should open for a reference.

    >>> reference_url("url:https://example.org/a")
    'https://example.org/a'
    >>> reference_url("ENVO:00000020")
    'http://purl.obolibrary.org/obo/ENVO_00000020'
    >>> reference_url("file:db/raw/deims/2eb3d86b-453c.json")
    'https://deims.org/2eb3d86b-453c'
    """
    snapshot = DEIMS_SNAPSHOT.fullmatch(reference)
    if snapshot:
        return f"https://deims.org/{snapshot.group(1)}"
    prefix, identifier = reference.split(":", 1)
    return LINKS[prefix].format(identifier)

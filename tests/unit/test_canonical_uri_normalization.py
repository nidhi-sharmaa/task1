"""Unit test: test_canonical_uri_normalization"""

from app.services.ingestion.canonical_uri import normalize_canonical_uri


def test_canonical_uri_normalization():
    assert normalize_canonical_uri("My-Doc.pdf", source_type="upload") == "upload://my-doc.pdf"
    uri = normalize_canonical_uri(
        "https://Example.com/path?utm_source=x&id=1", source_type="web"
    )
    assert uri == "https://example.com/path?id=1"
    assert normalize_canonical_uri("  foo//bar  ", source_type="upload") == "upload://foo/bar"

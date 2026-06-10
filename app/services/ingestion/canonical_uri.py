"""Canonical URI normalization for source and document identity."""

from __future__ import annotations

from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

# Query params stripped as irrelevant for identity (tracking, sessions, etc.).
_STRIP_QUERY_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "fbclid",
        "gclid",
        "ref",
        "session",
        "sessionid",
        "sid",
    }
)


def normalize_canonical_uri(raw: str, *, source_type: str = "upload") -> str:
    """Normalize a logical source reference into a stable canonical URI.

    Rules:
      * trim whitespace
      * normalize slashes (collapse repeats, no trailing slash)
      * lowercase hostnames for URLs
      * remove irrelevant query params; preserve meaningful identifiers
      * upload references use upload:// scheme (never raw filenames as storage keys)
    """
    value = (raw or "").strip()
    if not value:
        raise ValueError("canonical URI cannot be empty")

    if source_type == "upload":
        # Uploads: stable logical id under upload:// namespace.
        slug = value.replace("\\", "/").strip("/")
        while "//" in slug:
            slug = slug.replace("//", "/")
        return f"upload://{slug.lower()}"

    # Web / connector URLs.
    if "://" in value:
        parsed = urlparse(value)
        scheme = (parsed.scheme or "https").lower()
        hostname = (parsed.hostname or "").lower()
        port = parsed.port
        netloc = hostname
        if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
            netloc = f"{hostname}:{port}"

        path = parsed.path or "/"
        while "//" in path:
            path = path.replace("//", "/")
        if path != "/" and path.endswith("/"):
            path = path.rstrip("/")

        kept = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=True)
            if k.lower() not in _STRIP_QUERY_PARAMS
        ]
        query = urlencode(sorted(kept))
        return urlunparse((scheme, netloc, path, "", query, ""))

    # Opaque identifier (S3 key, connector ref, etc.).
    slug = value.replace("\\", "/").strip("/")
    while "//" in slug:
        slug = slug.replace("//", "/")
    return slug.lower()

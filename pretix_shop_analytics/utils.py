import hashlib


def short_hash(s: str) -> str:
    """Cache-busting fingerprint for the settings-driven dispatcher body."""
    return hashlib.md5((s or '').encode()).hexdigest()[:8]

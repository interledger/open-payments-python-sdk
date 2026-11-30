"""Public API of rfc3986-validator 0.1.1."""

from re import Match

__all__ = ["validate_rfc3986"]

def validate_rfc3986(url: str, rule: str = "URI") -> Match[str] | None: ...

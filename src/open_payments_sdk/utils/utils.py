"""
Common Utilities
"""


def get_default_headers() -> dict[str, str]:
    """
    Get default headers
    """
    return {"Content-Type": "application/json"}


def get_default_covered_components() -> tuple[str, ...]:
    """
    Return default covered components
    """
    return ("@method", "@target-uri")

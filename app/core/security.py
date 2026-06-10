"""Security primitives for contract boundary enforcement."""


class SecurityError(Exception):
    """Raised when a contract-scoped operation violates tenancy rules."""

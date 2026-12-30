"""Only these programs may be probed by the service."""

from . import claude, codex

SERVICES = {"claude": claude, "codex": codex}


def service(name):
    """Reject an unknown program before looking for an executable."""
    try:
        return SERVICES[name]
    except KeyError:
        raise ValueError("Unknown harness.") from None

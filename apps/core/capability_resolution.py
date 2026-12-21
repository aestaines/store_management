"""Pure capability resolution; not a request authorization boundary.

Callers must validate tenant, membership, branch, module entitlement and
action readiness before passing eligible capabilities. Existing runtime
authorization remains unchanged until integration is reviewed.
"""


def resolve_capabilities(*, eligible, inherited, allowed=(), denied=()):
    """Return eligible inherited/explicit grants, with explicit deny winning.

    All inputs contain canonical capability identifiers, never job titles.
    Unknown or unavailable actions cannot be granted by an override.
    """
    return frozenset((set(inherited) | set(allowed)) & set(eligible) - set(denied))

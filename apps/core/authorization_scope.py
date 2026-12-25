"""Strict identifiers for trusted authorization scope."""


def valid_scope_id(value):
    return type(value) is int and 0 < value < 2**63

"""A person's search words as a safe FTS5 ``MATCH`` expression, shared by the Ticket search and the
Loop history search."""

from __future__ import annotations


def fts_query(value: str) -> str:
    """A safe FTS5 MATCH expression: every token is quoted and prefix-matched."""
    tokens = [token.replace('"', " ") for token in value.split() if token.strip()]
    return " AND ".join(f'"{token}"*' for token in tokens)


__all__ = ["fts_query"]

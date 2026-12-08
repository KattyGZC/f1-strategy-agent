"""The shape of a log call's fields, shared by every layer that logs: the JSON formatter of the
adapters writes them as keys of the line (ADR 0016)."""

FIELDS = "fields"


def log_fields(**fields: object) -> dict[str, dict[str, object]]:
    """The `extra` of a log call: its fields become keys of the JSON line."""
    return {FIELDS: fields}

"""The guard on `--live-d1`: a run empties its database, so it takes only a scratch one."""

SUFFIX = "-verify"


def refusal(name: str, row_counts: dict[str, int]) -> str | None:
    """Why this D1 database must not be used, or None. `system_controls` holds one fixed row."""
    if not name.endswith(SUFFIX):
        return f"its name does not end in {SUFFIX!r}"
    used = sorted(t for t, count in row_counts.items() if count and t != "system_controls")
    return f"it already holds rows in {', '.join(used)}" if used else None

"""A stint may hold no lap: its last lap is the one before its first (ADR 0008).

OpenF1 writes such stints for a set fitted and changed before a lap ended on it, as in a pit-lane
start or a change under a red flag (26 rows from 2023 to 2026). The constraint keeps its name
and widens by one lap; every row it accepted before, it still accepts.

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade() -> None:
    op.execute("ALTER TABLE stint DROP CONSTRAINT stint_laps_ordered")
    op.execute(
        "ALTER TABLE stint ADD CONSTRAINT stint_laps_ordered CHECK (lap_start <= lap_end + 1)"
    )

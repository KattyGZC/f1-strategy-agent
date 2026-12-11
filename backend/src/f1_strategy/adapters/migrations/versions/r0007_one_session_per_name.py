"""One session of each name per meeting, which joins a race to the qualifying session holding
its starting grid (ADR 0006).

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade() -> None:
    op.execute(
        "ALTER TABLE session ADD CONSTRAINT session_meeting_key_session_name_key"
        " UNIQUE (meeting_key, session_name)"
    )

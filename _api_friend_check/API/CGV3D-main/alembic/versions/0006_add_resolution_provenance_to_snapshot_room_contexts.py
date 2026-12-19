"""add resolution provenance metadata_json to snapshot_room_contexts

Revision ID: 0006_add_resolution_provenance_to_snapshot_room_contexts
Revises: 0005_allow_conflict_snapshot_room_status
Create Date: 2026-11-23 18:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0006_add_resolution_provenance_to_snapshot_room_contexts"
down_revision: Union[str, Sequence[str], None] = "0005_allow_conflict_snapshot_room_status"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add non-null JSONB metadata_json column to snapshot_room_contexts for resolution provenance."""
    op.add_column(
        "snapshot_room_contexts",
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade() -> None:
    """Drop metadata_json column from snapshot_room_contexts without affecting other data."""
    op.drop_column("snapshot_room_contexts", "metadata_json")

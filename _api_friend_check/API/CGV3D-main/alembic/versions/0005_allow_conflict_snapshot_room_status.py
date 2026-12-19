"""allow CONFLICT resolution_status in snapshot_room_contexts

Revision ID: 0005_allow_conflict_snapshot_room_status
Revises: 0004_create_cgv_room_mappings_table
Create Date: 2026-11-23 18:10:00.000000

"""
from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0005_allow_conflict_snapshot_room_status"
down_revision: Union[str, Sequence[str], None] = "0004_create_cgv_room_mappings_table"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Extend ck_snapshot_room_contexts_status to permit 'CONFLICT' outcome from CGVRoomResolutionService."""
    op.drop_constraint(
        "ck_snapshot_room_contexts_status",
        "snapshot_room_contexts",
        type_="check",
    )
    op.create_check_constraint(
        "ck_snapshot_room_contexts_status",
        "snapshot_room_contexts",
        "resolution_status IN ('RESOLVED', 'UNRESOLVED', 'AMBIGUOUS', 'UNREGISTERED', 'CONFLICT')",
    )


def downgrade() -> None:
    """Restore original ck_snapshot_room_contexts_status check constraint."""
    op.drop_constraint(
        "ck_snapshot_room_contexts_status",
        "snapshot_room_contexts",
        type_="check",
    )
    op.create_check_constraint(
        "ck_snapshot_room_contexts_status",
        "snapshot_room_contexts",
        "resolution_status IN ('RESOLVED', 'UNRESOLVED', 'AMBIGUOUS', 'UNREGISTERED')",
    )

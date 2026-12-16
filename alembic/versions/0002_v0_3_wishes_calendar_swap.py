"""v0.3: multi-shift wishes, change tracking, two-sided shift swap

* shift_wishes: several marked shifts per day (existing "shift" wishes are moved here, an "any"
  wish becomes one mark per active shift type). schedule_wishes keeps the day-level off/leave rows.
* assignments.updated: modification time (backfilled from created) for "changed since last visit".
* users.schedule_seen_at: last visit of the schedule calendar.
* requests.target_assignment_id: the colleague's shift in a swap request.
* preferences.max_hours: overtime offers are multiples of 12 from now on (existing values rounded down).

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-16 16:30:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "shift_wishes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.Integer(), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("shift_type_id", sa.Integer(), nullable=False),
        sa.Column("created", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["shift_type_id"], ["shift_types.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("employee_id", "day", "shift_type_id"),
    )
    op.create_index(op.f("ix_shift_wishes_employee_id"), "shift_wishes", ["employee_id"], unique=False)
    op.create_index(op.f("ix_shift_wishes_month"), "shift_wishes", ["month"], unique=False)

    conn = op.get_bind()
    # data: move shift / any wishes into shift_wishes
    conn.execute(sa.text(
        "INSERT INTO shift_wishes (employee_id, month, day, shift_type_id, created) "
        "SELECT employee_id, month, day, shift_type_id, CURRENT_TIMESTAMP FROM schedule_wishes "
        "WHERE kind = 'shift' AND shift_type_id IS NOT NULL"))
    conn.execute(sa.text(
        "INSERT INTO shift_wishes (employee_id, month, day, shift_type_id, created) "
        "SELECT w.employee_id, w.month, w.day, s.id, CURRENT_TIMESTAMP FROM schedule_wishes w "
        "JOIN shift_types s ON s.active = 1 WHERE w.kind = 'any'"))
    conn.execute(sa.text("DELETE FROM schedule_wishes WHERE kind IN ('shift', 'any')"))
    conn.execute(sa.text("UPDATE preferences SET max_hours = (max_hours / 12) * 12 WHERE max_hours % 12 <> 0"))

    with op.batch_alter_table("assignments") as b:
        b.add_column(sa.Column("updated", sa.DateTime(), nullable=True))
    conn.execute(sa.text("UPDATE assignments SET updated = created"))
    with op.batch_alter_table("assignments") as b:
        b.alter_column("updated", existing_type=sa.DateTime(), nullable=False)

    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("schedule_seen_at", sa.DateTime(), nullable=True))

    with op.batch_alter_table("requests") as b:
        b.add_column(sa.Column("target_assignment_id", sa.Integer(), nullable=True))
        b.create_foreign_key("fk_requests_target_assignment", "assignments", ["target_assignment_id"], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    with op.batch_alter_table("requests") as b:
        b.drop_constraint("fk_requests_target_assignment", type_="foreignkey")
        b.drop_column("target_assignment_id")
    with op.batch_alter_table("users") as b:
        b.drop_column("schedule_seen_at")
    with op.batch_alter_table("assignments") as b:
        b.drop_column("updated")
    conn = op.get_bind()
    # keep one shift wish per day (the first shift type) as a legacy "shift" wish where the day has no off/leave row
    conn.execute(sa.text(
        "INSERT INTO schedule_wishes (employee_id, month, day, kind, shift_type_id) "
        "SELECT employee_id, month, day, 'shift', MIN(shift_type_id) FROM shift_wishes sw "
        "WHERE NOT EXISTS (SELECT 1 FROM schedule_wishes w WHERE w.employee_id = sw.employee_id AND w.day = sw.day) "
        "GROUP BY employee_id, month, day"))
    op.drop_index(op.f("ix_shift_wishes_month"), table_name="shift_wishes")
    op.drop_index(op.f("ix_shift_wishes_employee_id"), table_name="shift_wishes")
    op.drop_table("shift_wishes")

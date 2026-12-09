"""Audit a reassignment of a withdrawal whose claimant was disabled."""

from alembic import op

revision = "20261209_withdrawal_handoff"
down_revision = "20261202_payout_decision_time"


def upgrade():
    op.execute(
        "ALTER TABLE withdrawal_actions ADD COLUMN previous_claimant_id UUID "
        "REFERENCES users(id) ON DELETE RESTRICT"
    )
    op.drop_constraint("withdrawal_actions_action_check", "withdrawal_actions", type_="check")
    op.create_check_constraint(
        "withdrawal_actions_action_check",
        "withdrawal_actions",
        "action IN ('start','confirm','reject','takeover')",
    )


def downgrade():
    raise RuntimeError("Retain withdrawal handoff and audit history")

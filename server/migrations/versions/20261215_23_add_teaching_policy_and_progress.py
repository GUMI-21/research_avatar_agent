"""Add expression policy and template progress columns to teaching tables."""

from alembic import op
import sqlalchemy as sa

revision = "20261215_23"
down_revision = "20261020_22"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("teaching_session_states") as batch_op:
        batch_op.add_column(
            sa.Column("expression_policy", sa.String(32), nullable=False, server_default="joint_llm"),
        )
        batch_op.add_column(
            sa.Column("current_stage", sa.String(32), nullable=False, server_default="intro"),
        )
        batch_op.add_column(
            sa.Column("current_item_index", sa.Integer(), nullable=False, server_default="0"),
        )
        batch_op.add_column(
            sa.Column("consecutive_errors", sa.Integer(), nullable=False, server_default="0"),
        )
        batch_op.add_column(
            sa.Column("lesson_completed", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
        batch_op.create_check_constraint("ck_teaching_item_index_nonnegative", "current_item_index >= 0")
        batch_op.create_check_constraint("ck_teaching_errors_nonnegative", "consecutive_errors >= 0")

    with op.batch_alter_table("teaching_presentations") as batch_op:
        batch_op.add_column(
            sa.Column("expression_policy", sa.String(32), nullable=False, server_default="joint_llm"),
        )
        batch_op.add_column(
            sa.Column("policy_reason", sa.String(64), nullable=True),
        )


def downgrade() -> None:
    with op.batch_alter_table("teaching_presentations") as batch_op:
        batch_op.drop_column("policy_reason")
        batch_op.drop_column("expression_policy")

    with op.batch_alter_table("teaching_session_states") as batch_op:
        batch_op.drop_constraint("ck_teaching_errors_nonnegative", type_="check")
        batch_op.drop_constraint("ck_teaching_item_index_nonnegative", type_="check")
        batch_op.drop_column("lesson_completed")
        batch_op.drop_column("consecutive_errors")
        batch_op.drop_column("current_item_index")
        batch_op.drop_column("current_stage")
        batch_op.drop_column("expression_policy")

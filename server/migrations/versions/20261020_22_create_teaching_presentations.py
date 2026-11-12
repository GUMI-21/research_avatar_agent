"""Store one validated teaching presentation per successful Run."""

from alembic import op
import sqlalchemy as sa

revision = "20261020_22"
down_revision = "20261020_21"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "teaching_presentations",
        sa.Column("run_id", sa.String(36), nullable=False),
        sa.Column("client_id", sa.String(64), nullable=False),
        sa.Column("course_id", sa.String(64), nullable=False),
        sa.Column("lesson_id", sa.String(64), nullable=False),
        sa.Column("course_version", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("avatar", sa.JSON(), nullable=False),
        sa.Column("fallback_reason", sa.String(64), nullable=True),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("run_id"),
    )


def downgrade() -> None:
    op.drop_table("teaching_presentations")

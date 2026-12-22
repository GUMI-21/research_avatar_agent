"""Add emotion recognition and affective intent audit columns to teaching presentations."""

from alembic import op
import sqlalchemy as sa

revision = "20261222_24"
down_revision = "20261215_23"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("teaching_presentations") as batch_op:
        batch_op.add_column(sa.Column("emotion_label", sa.String(32), nullable=True))
        batch_op.add_column(sa.Column("emotion_confidence", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("emotion_latency_ms", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("affective_intent", sa.String(64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("teaching_presentations") as batch_op:
        batch_op.drop_column("affective_intent")
        batch_op.drop_column("emotion_latency_ms")
        batch_op.drop_column("emotion_confidence")
        batch_op.drop_column("emotion_label")

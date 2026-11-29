"""variant parent on drafts; decisions are unique per Draft version, not per Draft

Revision ID: 0016_review_fixes
Revises: 0015_sequences
"""

import sqlalchemy as sa
from alembic import op

revision = "0016_review_fixes"
down_revision = "0015_sequences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("drafts", sa.Column("variant_of", sa.Integer(), nullable=True))
    # Variants made before this migration are linked to the oldest Draft of their slot
    op.execute(
        """
        UPDATE drafts d SET variant_of = root.root_id
        FROM (
            SELECT account_id, kind, contact_role, sequence_id, step_day, MIN(draft_id) AS root_id
            FROM drafts WHERE version = 1 GROUP BY 1, 2, 3, 4, 5
        ) root
        WHERE d.origin = 'variant'
          AND d.account_id = root.account_id AND d.kind = root.kind
          AND d.contact_role = root.contact_role
          AND d.sequence_id IS NOT DISTINCT FROM root.sequence_id
          AND d.step_day IS NOT DISTINCT FROM root.step_day
        """
    )
    op.drop_constraint("uq_draft_decisions_draft", "draft_decisions", type_="unique")
    op.create_unique_constraint(
        "uq_draft_decisions_version", "draft_decisions", ["account_id", "draft_id", "version"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_draft_decisions_version", "draft_decisions", type_="unique")
    op.create_unique_constraint(
        "uq_draft_decisions_draft", "draft_decisions", ["account_id", "draft_id"]
    )
    op.drop_column("drafts", "variant_of")

"""Which version of each dataset is current. The newest version is not always it: when a
source goes back to earlier values, the earlier version is current again."""

from alembic import op

revision = "0002_current_dataset"
down_revision = "0001_training_tables"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE ml.dataset_current (
        name TEXT PRIMARY KEY, dataset_version TEXT NOT NULL REFERENCES ml.dataset_version(id),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now())""")
    op.execute("""INSERT INTO ml.dataset_current (name, dataset_version)
        SELECT DISTINCT ON (name) name, id FROM ml.dataset_version WHERE status = 'ready' ORDER BY name, created_at DESC""")


def downgrade():
    op.execute("DROP TABLE ml.dataset_current")

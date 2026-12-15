"""Agrega un indice para las consultas por fecha de salida."""

from alembic import op

revision = "0002_fecha_salida"
down_revision = "0001_inicial"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_registros_parqueo_fecha_salida", "registros_parqueo", ["fecha_salida"])


def downgrade():
    op.drop_index("ix_registros_parqueo_fecha_salida", table_name="registros_parqueo")

"""Esquema original de espacios, registros, eventos y usuarios."""

from alembic import op
import sqlalchemy as sa

revision = "0001_inicial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "espacios",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("zona", sa.String(10), nullable=False),
        sa.Column("estado", sa.String(15), nullable=False),
        sa.Column("mock_sensor_id", sa.String(30), nullable=False, unique=True),
        sa.Column("actualizado_en", sa.DateTime(timezone=True)),
        sa.Column("brazo_abierto", sa.Boolean(), nullable=False),
        sa.Column("brazo_motivo", sa.String(15)),
        sa.Column("brazo_abierto_desde", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_espacios_zona", "espacios", ["zona"])
    op.create_table(
        "usuarios",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(50), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(200), nullable=False),
        sa.Column("rol", sa.String(20), nullable=False),
        sa.Column("activo", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "registros_parqueo",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("placa", sa.String(12), nullable=False),
        sa.Column("fecha_entrada", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fecha_salida", sa.DateTime(timezone=True)),
        sa.Column("espacio_id", sa.Integer(), sa.ForeignKey("espacios.id"), nullable=False),
        sa.Column("costo", sa.Numeric(10, 2)),
        sa.Column("referencia_pago", sa.String(60)),
    )
    op.create_index("ix_registros_parqueo_placa", "registros_parqueo", ["placa"])
    op.create_table(
        "eventos_brazo",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("espacio_id", sa.Integer(), sa.ForeignKey("espacios.id")),
        sa.Column("accion", sa.String(30), nullable=False),
        sa.Column("detalle", sa.String(255)),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_eventos_brazo_timestamp", "eventos_brazo", ["timestamp"])


def downgrade():
    op.drop_table("eventos_brazo")
    op.drop_table("registros_parqueo")
    op.drop_table("usuarios")
    op.drop_table("espacios")

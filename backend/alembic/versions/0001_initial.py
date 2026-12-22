"""Initial hotel schema."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None


def upgrade():
    op.create_table('callback_requests',
    sa.Column('customer_name', sa.String(), nullable=False),
    sa.Column('customer_phone', sa.String(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('status', sa.Enum('pending', 'completed', name='callback_status'), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_callback_requests'))
    )
    op.create_table('hotel_info',
    sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('address', sa.Text(), nullable=False),
    sa.Column('city', sa.String(), nullable=False),
    sa.Column('state', sa.String(), nullable=False),
    sa.Column('contact_number', sa.String(), nullable=False),
    sa.Column('email', sa.String(), nullable=False),
    sa.Column('check_in_time', sa.Time(), nullable=False),
    sa.Column('check_out_time', sa.Time(), nullable=False),
    sa.Column('restaurant_opening_time', sa.Time(), nullable=False),
    sa.Column('restaurant_closing_time', sa.Time(), nullable=False),
    sa.Column('amenities', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('cancellation_policy', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('additional_information', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('id = 1', name=op.f('ck_hotel_info_singleton')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_hotel_info'))
    )
    op.create_table('room_types',
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('capacity', sa.Integer(), nullable=False),
    sa.Column('total_count', sa.Integer(), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('facilities', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('rate_per_night', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("rate_per_night >= 0 AND rate_per_night <> 'NaN'", name=op.f('ck_room_types_rate')),
    sa.CheckConstraint('capacity > 0', name=op.f('ck_room_types_capacity')),
    sa.CheckConstraint('total_count >= 0', name=op.f('ck_room_types_stock')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_room_types')),
    sa.UniqueConstraint('name', name=op.f('uq_room_types_name'))
    )
    op.create_table('table_types',
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('capacity', sa.Integer(), nullable=False),
    sa.Column('total_count', sa.Integer(), nullable=False),
    sa.Column('reservation_duration_minutes', sa.Integer(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('capacity > 0', name=op.f('ck_table_types_capacity')),
    sa.CheckConstraint('reservation_duration_minutes > 0', name=op.f('ck_table_types_duration')),
    sa.CheckConstraint('total_count >= 0', name=op.f('ck_table_types_stock')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_table_types')),
    sa.UniqueConstraint('name', name=op.f('uq_table_types_name'))
    )
    op.create_table('bookings',
    sa.Column('booking_reference', sa.String(), nullable=False),
    sa.Column('customer_name', sa.String(), nullable=False),
    sa.Column('customer_phone', sa.String(), nullable=False),
    sa.Column('booking_type', sa.Enum('room', 'table', name='booking_type'), nullable=False),
    sa.Column('room_type_id', sa.Uuid(), nullable=True),
    sa.Column('table_type_id', sa.Uuid(), nullable=True),
    sa.Column('guest_count', sa.Integer(), nullable=False),
    sa.Column('quantity', sa.Integer(), server_default='1', nullable=False),
    sa.Column('start_time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('end_time', sa.DateTime(timezone=True), nullable=False),
    sa.Column('total_amount', sa.Numeric(precision=12, scale=2), nullable=False),
    sa.Column('status', sa.Enum('confirmed', 'cancelled', 'completed', name='booking_status'), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("(booking_type = 'room' AND room_type_id IS NOT NULL AND table_type_id IS NULL) OR (booking_type = 'table' AND table_type_id IS NOT NULL AND room_type_id IS NULL)", name=op.f('ck_bookings_matching_inventory')),
    sa.CheckConstraint("total_amount >= 0 AND total_amount <> 'NaN'", name=op.f('ck_bookings_amount')),
    sa.CheckConstraint('end_time > start_time', name=op.f('ck_bookings_interval')),
    sa.CheckConstraint('guest_count > 0', name=op.f('ck_bookings_guests')),
    sa.CheckConstraint('quantity > 0', name=op.f('ck_bookings_quantity')),
    sa.ForeignKeyConstraint(['room_type_id'], ['room_types.id'], name=op.f('fk_bookings_room_type_id')),
    sa.ForeignKeyConstraint(['table_type_id'], ['table_types.id'], name=op.f('fk_bookings_table_type_id')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_bookings')),
    sa.UniqueConstraint('booking_reference', name=op.f('uq_bookings_booking_reference'))
    )
    op.create_index(op.f('ix_bookings_customer_phone'), 'bookings', ['customer_phone'], unique=False)
    op.create_index('ix_room_dates', 'bookings', ['room_type_id', 'start_time', 'end_time'], unique=False)
    op.create_index('ix_table_times', 'bookings', ['table_type_id', 'start_time', 'end_time'], unique=False)


def downgrade():
    op.drop_index('ix_table_times', table_name='bookings')
    op.drop_index('ix_room_dates', table_name='bookings')
    op.drop_index(op.f('ix_bookings_customer_phone'), table_name='bookings')
    op.drop_table('bookings')
    op.drop_table('table_types')
    op.drop_table('room_types')
    op.drop_table('hotel_info')
    op.drop_table('callback_requests')
    for name in ("booking_type", "booking_status", "callback_status"):
        postgresql.ENUM(name=name).drop(op.get_bind(), checkfirst=False)

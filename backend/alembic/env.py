import asyncio

from alembic import context

import app.models
from app.db.base import Base


def migrate(connection=None):
    context.configure(
        connection=connection, dialect_name="postgresql",
        target_metadata=Base.metadata, literal_binds=connection is None,
    )
    with context.begin_transaction():
        context.run_migrations()


async def online():
    from app.db.session import engine

    try:
        async with engine.connect() as connection:
            await connection.run_sync(migrate)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    migrate()
else:
    try:
        asyncio.run(online())
    except Exception as exc:
        raise SystemExit(f"Migration failed ({type(exc).__name__}). Check DATABASE_URL and schema.") from None

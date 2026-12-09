from alembic import context
from app.db.session import get_engine

# The migration owns this connection and checks all FKs before committing.
# SQLite requires FK enforcement off while rebuilding legacy tables.
with get_engine().connect() as connection:
    connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
    connection.commit()
    try:
        with connection.begin():
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            context.configure(connection=connection, render_as_batch=True)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        connection.commit()

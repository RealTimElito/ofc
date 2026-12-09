"""Verified adoption of reviewed schemas and project/identity/revision/job storage.

All DDL is frozen in schema_0001.json. Unknown schemas fail without stamping.
Original file bytes are never moved or guessed by filename.
"""

import json
from pathlib import Path

from alembic import op
from sqlalchemy import inspect, text

revision = "0001_hardening"
down_revision = None
branch_labels = None
depends_on = None

OPTIONAL = {
    "report_projects": {
        "document_ids_json": "TEXT DEFAULT '[]'",
        "example_file_ids_json": "TEXT DEFAULT '[]'",
        "use_all_examples": "BOOLEAN DEFAULT 1",
        "style_notes_md": "TEXT DEFAULT ''",
        "style_notes_key": "VARCHAR(64) DEFAULT ''",
        "theme_json": "TEXT DEFAULT '{}'",
    },
    "documents": {"stored_docx_path": "TEXT DEFAULT ''"},
}
ADDED = {
    "report_projects": {
        "owner_id": "INTEGER REFERENCES users(id)",
        "version": "INTEGER NOT NULL DEFAULT 1",
        "editorial_status": "VARCHAR(20) NOT NULL DEFAULT 'draft'",
        "current_revision_id": "INTEGER REFERENCES report_revisions(id)",
        "snapshot_json": "TEXT NOT NULL DEFAULT '{}'",
    },
    "documents": {"source_revision_id": "INTEGER REFERENCES report_revisions(id)"},
}


def upgrade():
    conn = op.get_bind()
    schema = json.loads((Path(__file__).parents[1] / "schema_0001.json").read_text())
    existing = set(inspect(conn).get_table_names()) - {"alembic_version"}
    legacy = schema["legacy"]
    if existing and existing != set(legacy):
        raise RuntimeError("Unrecognized pre-Alembic table set; operator review required")
    for name in existing:
        columns = {c["name"]: str(c["type"]) for c in inspect(conn).get_columns(name)}
        required = set(legacy[name]) - set(OPTIONAL.get(name, {}))
        if not required <= set(columns) or set(columns) - set(legacy[name]):
            raise RuntimeError(f"Unrecognized legacy columns in {name}")
        if any(columns[c] != legacy[name][c] for c in columns):
            raise RuntimeError(f"Legacy type mismatch in {name}")
    # Create new parent tables first; legacy existing tables retain original IDs/bytes.
    for table in schema["tables"]:
        name = table["name"]
        if name not in existing:
            conn.exec_driver_sql(table["sql"])
            for index in table["indexes"]:
                conn.exec_driver_sql(index)
    conn.execute(
        text(
            "INSERT INTO projects(id,name,holding) VALUES(1,'Legacy holding — explicit assignment required',1)"
        )
    )
    for name in existing:
        columns = {c["name"] for c in inspect(conn).get_columns(name)}
        for col, ddl in OPTIONAL.get(name, {}).items():
            if col not in columns:
                conn.exec_driver_sql(f"ALTER TABLE {name} ADD COLUMN {col} {ddl}")
        conn.exec_driver_sql(
            f"ALTER TABLE {name} ADD COLUMN workspace_id INTEGER NOT NULL DEFAULT 1 REFERENCES projects(id)"
        )
        for col, ddl in ADDED.get(name, {}).items():
            conn.exec_driver_sql(f"ALTER TABLE {name} ADD COLUMN {col} {ddl}")
        conn.exec_driver_sql(f"CREATE INDEX ix_{name}_workspace_id ON {name}(workspace_id)")
    if existing:
        conn.exec_driver_sql(
            "CREATE UNIQUE INDEX uq_document_revision ON documents(source_revision_id)"
        )
        # Never choose the most recent of duplicate filenames. Record every unresolved binary.
        for row in conn.execute(
            text(
                "SELECT id,filename,stored_docx_path FROM documents WHERE lower(format)='docx' OR lower(filename) LIKE '%.docx'"
            )
        ):
            count = conn.execute(
                text("SELECT count(*) FROM uploaded_files WHERE original_name=:name"),
                {"name": row.filename},
            ).scalar()
            if not row.stored_docx_path or not Path(row.stored_docx_path).is_file():
                reason = "ambiguous_filename" if count > 1 else "binary_requires_explicit_mapping"
                conn.execute(
                    text(
                        "INSERT INTO migration_issues(object_ref,reason,resolved) VALUES(:ref,:reason,0)"
                    ),
                    {"ref": f"document:{row.id}", "reason": reason},
                )
    for name in ("documents", "uploaded_files", "saved_queries", "db_connections"):
        conn.exec_driver_sql(
            f"CREATE TRIGGER revoke_deleted_{name} AFTER DELETE ON {name} BEGIN DELETE FROM source_shares WHERE kind='{name}' AND object_id=old.id; END"
        )
    for name in ("report_revisions", "approvals"):
        conn.exec_driver_sql(
            f"CREATE TRIGGER immutable_{name}_update BEFORE UPDATE ON {name} BEGIN SELECT RAISE(ABORT, 'immutable review record'); END"
        )
        conn.exec_driver_sql(
            f"CREATE TRIGGER immutable_{name}_delete BEFORE DELETE ON {name} BEGIN SELECT RAISE(ABORT, 'immutable review record'); END"
        )
    if conn.exec_driver_sql("PRAGMA foreign_key_check").first():
        raise RuntimeError("Foreign key violations; repair a copy before upgrading")


def downgrade():
    raise RuntimeError("Destructive downgrade disabled; restore a matching pre-upgrade backup")

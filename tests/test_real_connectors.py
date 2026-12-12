"""Opt-in trials against disposable PostgreSQL/MySQL containers, never production."""

import json
import os
import subprocess
import time
import uuid
from pathlib import Path

import pytest
from app.config import get_settings
from app.models import DbConnection
from app.services.crypto import encrypt_secret
from app.services.db_connector import build_engine, run_query
from sqlalchemy import create_engine, text

pytestmark = [
    pytest.mark.connectors,
    pytest.mark.skipif(
        os.environ.get("OFC_TEST_CONNECTORS") != "1",
        reason="Set OFC_TEST_CONNECTORS=1 for disposable Docker engine trials",
    ),
]


@pytest.mark.parametrize(
    "dialect,image,port",
    [
        (
            "postgresql",
            "postgres:17-alpine@sha256:18cfe3ef5e6815560c98237d6216d1e5119702fb0f3894c8785dd58b8bbe5d73",
            5432,
        ),
        (
            "mysql",
            "mysql:8.4@sha256:32e5836cf9530d670b55a27114f647c7d6bca27efacb87b47f83b41e7362c378",
            3306,
        ),
    ],
)
def test_real_engine_policy(app_env, dialect, image, port):
    name = "ofc-qualify-" + uuid.uuid4().hex[:10]
    env = (
        ["-e", "POSTGRES_PASSWORD=synthetic-admin", "-e", "POSTGRES_DB=fixture"]
        if dialect == "postgresql"
        else ["-e", "MYSQL_ROOT_PASSWORD=synthetic-admin", "-e", "MYSQL_DATABASE=fixture"]
    )
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-d",
            "--name",
            name,
            "--label",
            "ofc.disposable=true",
            "--memory",
            "768m",
            "-p",
            f"127.0.0.1::{port}",
            *env,
            image,
        ],
        check=True,
        capture_output=True,
    )
    started = time.monotonic()
    try:
        address = subprocess.check_output(["docker", "port", name, str(port)], text=True).strip()
        host_port = int(address.rsplit(":", 1)[1])
        driver = "postgresql+psycopg2" if dialect == "postgresql" else "mysql+pymysql"
        admin = "postgres" if dialect == "postgresql" else "root"
        engine = create_engine(f"{driver}://{admin}:synthetic-admin@127.0.0.1:{host_port}/fixture")
        for _ in range(120):
            try:
                with engine.connect() as conn:
                    conn.execute(text("select 1"))
                break
            except Exception:
                time.sleep(0.5)
        else:
            raise AssertionError("Disposable engine failed to start")
        with engine.begin() as conn:
            version = conn.execute(text("select version()")).scalar()
            conn.execute(
                text(
                    "create table results(metric varchar(40),value integer,unit varchar(40),period varchar(40))"
                )
            )
            conn.execute(text("insert into results values ('widgets',42,'count','2026-Q4')"))
            conn.execute(text("create table work(n integer)"))
            conn.execute(text("insert into work values (:n)"), [{"n": i} for i in range(2000)])
            if dialect == "postgresql":
                conn.execute(text("CREATE ROLE reader LOGIN PASSWORD 'synthetic-reader'"))
                conn.execute(text("GRANT CONNECT ON DATABASE fixture TO reader"))
                conn.execute(text("GRANT USAGE ON SCHEMA public TO reader"))
                conn.execute(text("GRANT SELECT ON ALL TABLES IN SCHEMA public TO reader"))
            else:
                conn.execute(text("CREATE USER 'reader'@'%' IDENTIFIED BY 'synthetic-reader'"))
                conn.execute(text("GRANT SELECT ON fixture.* TO 'reader'@'%'"))
        settings = get_settings()
        settings.ofc_allowed_db_hosts = f"127.0.0.1:{host_port}"
        settings.ofc_query_timeout_seconds = 1
        source = DbConnection(
            dialect=dialect,
            dsn_enc=encrypt_secret(
                f"{driver}://reader:synthetic-reader@127.0.0.1:{host_port}/fixture"
            ),
        )
        result = run_query(source, "select * from results")
        assert result["rows"][0]["value"] == 42
        assert run_query(source, "select * from work", limit=10)["truncated"]
        readonly = build_engine(source)
        try:
            with readonly.begin() as conn:
                with pytest.raises(Exception):
                    conn.execute(text("insert into results values ('bad',1,'bad','bad')"))
        finally:
            readonly.dispose()
        tick = time.monotonic()
        with pytest.raises(ValueError):
            run_query(
                source, "select sum(a.n*b.n+c.n) from work a cross join work b cross join work c"
            )
        elapsed = time.monotonic() - tick
        assert elapsed < 8
        # A timeout must not poison future requests or exhaust the connection semaphore.
        assert run_query(source, "select * from results")["row_count"] == 1
        evidence = {
            "dialect": dialect,
            "image": image,
            "version": version,
            "readonly_identity": "reader (SELECT only)",
            "result_rows": 1,
            "timeout_seconds": round(elapsed, 3),
            "recovery_query": "pass",
            "total_seconds": round(time.monotonic() - started, 3),
        }
        output = Path(os.environ.get("OFC_EVIDENCE_DIR", "/tmp/ofc-evidence"))
        output.mkdir(exist_ok=True, parents=True)
        (output / f"connector-{dialect}.json").write_text(json.dumps(evidence, indent=2))
        engine.dispose()
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)

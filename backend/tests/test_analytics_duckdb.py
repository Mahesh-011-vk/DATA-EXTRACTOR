from __future__ import annotations

import duckdb
import pandas as pd
import pytest

from app.core.exceptions import ValidationRejectedError
from app.services.analytics import validate_and_rewrite_readonly_sql
from tests.conftest import login_as


def test_deterministic_pandas_and_sandboxed_duckdb_queries(test_env) -> None:
    app, _, _, _ = test_env
    client, csrf = login_as(app, "eng1@acme.com")

    csv_bytes = (
        b"Department,Spend_USD,Status\n"
        b"Engineering,48900,Completed\n"
        b"Engineering,15200,Completed\n"
        b"HR,10000,In Progress\n"
    )

    health = client.get("/api/v1/analytics/health")
    assert health.status_code == 200
    assert health.json()["available"] is True
    assert health.json()["external_ai_enabled"] is False

    # Deterministic Pandas NL summary
    res_summary = client.post(
        "/api/v1/analytics/dataset",
        params={"question": "What is the total Spend_USD?"},
        files={"file": ("spend.csv", csv_bytes, "text/csv")},
        headers={"X-CSRF-Token": csrf},
    )
    assert res_summary.status_code == 200
    body = res_summary.json()
    assert body["row_count"] == 3
    assert body["profile"]["numeric_summary"]["Spend_USD"]["sum"] == 74100.0
    assert "74,100.00" in body["answer"]

    # Valid constrained DuckDB SELECT aggregation via legacy /api/analyze
    res_sql = client.post(
        "/api/analyze",
        params={
            "question": "Aggregate by department",
            "sql": "SELECT Department, SUM(Spend_USD) AS total_spend FROM dataset GROUP BY Department ORDER BY total_spend DESC",
        },
        files={"file": ("spend.csv", csv_bytes, "text/csv")},
        headers={"X-CSRF-Token": csrf},
    )
    assert res_sql.status_code == 200
    qres = res_sql.json()["query_result"]
    assert qres["rows"][0] == {"Department": "Engineering", "total_spend": 64100}


@pytest.mark.parametrize(
    "malicious_sql",
    [
        "DROP TABLE dataset",
        "INSERT INTO dataset VALUES ('X', 1, 'bad')",
        "ATTACH '/tmp/evil.db' AS evil",
        "COPY dataset TO '/tmp/leak.csv'",
        "PRAGMA version",
        "SET enable_external_access = true",
        "SELECT * FROM read_csv('/etc/passwd')",
        "SELECT * FROM read_parquet('secret.parquet')",
        "SELECT * FROM glob('*')",
        "SELECT * FROM duckdb_secrets()",
        "SELECT getenv('SECRET_KEY')",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM pg_catalog.pg_tables",
        "SELECT 1; DROP TABLE dataset",
        "WITH c AS (SELECT * FROM duckdb_secrets()) SELECT * FROM c",
        "SELECT * FROM '/etc/passwd'",
        "SELECT * FROM range(10000000)",
        "SELECT * FROM generate_series(1, 10000000)",
        "SELECT * FROM duckdb_settings()",
        "SELECT current_setting('threads')",
        "SELECT * FROM dataset a CROSS JOIN dataset b CROSS JOIN dataset c CROSS JOIN dataset d",
        "SELECT * FROM (VALUES (1, 'a')) AS t(id, val)",
    ],
)
def test_sql_ast_validator_rejects_unsafe_duckdb_queries(malicious_sql: str) -> None:
    with pytest.raises(ValidationRejectedError):
        validate_and_rewrite_readonly_sql(malicious_sql)


def test_raw_duckdb_sandbox_lockdown_blocks_io_extensions_and_reconfig() -> None:
    """Verify DuckDB's own runtime configuration enforces isolation even below AST layer."""
    conn = duckdb.connect(database=":memory:")
    try:
        conn.execute("SET threads = 1")
        conn.execute("SET memory_limit = '128MB'")
        conn.execute("SET max_temp_directory_size = '0B'")
        conn.execute("SET enable_external_access = false")
        conn.execute("SET allow_unsigned_extensions = false")
        conn.execute("SET allow_community_extensions = false")
        conn.execute("SET autoinstall_known_extensions = false")
        conn.execute("SET autoload_known_extensions = false")
        conn.execute("SET lock_configuration = true")
        conn.register("dataset", pd.DataFrame({"id": [1], "name": ["alpha"]}))

        for forbidden_stmt in (
            "SELECT * FROM read_csv('/etc/passwd')",
            "SELECT * FROM duckdb_secrets()",
            "COPY dataset TO '/tmp/duckdb_leak_test.csv'",
            "INSTALL httpfs",
            "LOAD httpfs",
            "ATTACH '/tmp/duckdb_evil.db' AS evil",
            "SET enable_external_access = true",
        ):
            with pytest.raises(duckdb.Error):
                conn.execute(forbidden_stmt).fetchall()
    finally:
        conn.close()

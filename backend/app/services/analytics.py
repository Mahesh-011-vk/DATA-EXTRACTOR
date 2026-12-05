from __future__ import annotations

import io
import json
import re
import threading
from typing import Any

from app.core.config import Settings
from app.core.exceptions import AppError, ValidationRejectedError


def _require_analytics_packages() -> tuple[Any, Any, Any, Any]:
    try:
        import duckdb
        import pandas as pd
        import sqlglot
        from sqlglot import exp
    except ImportError as exc:  # pragma: no cover - slim serverless RAG deploys omit heavy tabular libs
        raise AppError(
            "analytics_unavailable",
            "Tabular SQL analytics requires duckdb, pandas, and sqlglot (disabled in slim serverless builds).",
            status_code=501,
        ) from exc
    return duckdb, pd, sqlglot, exp


def _disallowed_ast_types(exp: Any) -> tuple[type, ...]:
    return tuple(
        cls
        for cls in (
            getattr(exp, "Insert", None),
            getattr(exp, "Update", None),
            getattr(exp, "Delete", None),
            getattr(exp, "Drop", None),
            getattr(exp, "Create", None),
            getattr(exp, "Alter", None),
            getattr(exp, "Merge", None),
            getattr(exp, "Copy", None),
            getattr(exp, "Attach", None),
            getattr(exp, "Detach", None),
            getattr(exp, "Pragma", None),
            getattr(exp, "Set", None),
            getattr(exp, "Command", None),
            getattr(exp, "Transaction", None),
            getattr(exp, "Commit", None),
            getattr(exp, "Rollback", None),
            getattr(exp, "Into", None),
            getattr(exp, "File", None),
            getattr(exp, "ReadCSV", None),
            getattr(exp, "GenerateSeries", None),
            getattr(exp, "Unnest", None),
            getattr(exp, "TableFromRows", None),
            getattr(exp, "Values", None),
        )
        if cls is not None
    )

ALLOWED_SQL_FUNCTIONS = {
    "count",
    "sum",
    "avg",
    "min",
    "max",
    "median",
    "stddev",
    "stddev_samp",
    "stddev_pop",
    "var_samp",
    "coalesce",
    "nullif",
    "round",
    "abs",
    "ceil",
    "floor",
    "lower",
    "upper",
    "trim",
    "length",
    "substr",
    "substring",
    "concat",
    "replace",
    "strftime",
    "date_trunc",
    "extract",
    "cast",
    "try_cast",
    "row_number",
    "rank",
    "dense_rank",
    "approx_count_distinct",
    "quantile_cont",
}

def validate_and_rewrite_readonly_sql(sql_query: str, max_rows: int = 200) -> str:
    """
    Validate SQL via sqlglot AST:
    - Single statement only
    - SELECT / UNION of SELECTs only
    - Only table 'dataset' (or declared CTE aliases) permitted, no schema/catalog qualification
    - Allowlisted scalar/aggregate SQL functions only (blocks file/network/system functions)
    - Enforces LIMIT <= max_rows
    """
    _, _, sqlglot, exp = _require_analytics_packages()
    disallowed_ast_types = _disallowed_ast_types(exp)
    cleaned = sql_query.strip().rstrip(";").strip()
    if not cleaned:
        raise ValidationRejectedError("SQL query cannot be empty.", code="invalid_sql", status_code=400)
    if len(cleaned) > 2000:
        raise ValidationRejectedError("SQL query exceeds 2,000 characters.", code="invalid_sql", status_code=400)

    try:
        parsed_list = sqlglot.parse(cleaned, read="duckdb")
    except sqlglot.errors.ParseError as exc:
        raise ValidationRejectedError(f"Invalid SQL syntax: {exc}", code="invalid_sql", status_code=400) from exc

    if len(parsed_list) != 1 or parsed_list[0] is None:
        raise ValidationRejectedError("Only a single SELECT statement is permitted.", code="unsafe_sql_rejected", status_code=400)

    root = parsed_list[0]
    if not isinstance(root, (exp.Select, exp.Union)):
        raise ValidationRejectedError("Only read-only SELECT queries are allowed.", code="unsafe_sql_rejected", status_code=400)

    if disallowed_ast_types and any(isinstance(node, disallowed_ast_types) for node in root.walk()):
        raise ValidationRejectedError("Disallowed SQL operation detected.", code="unsafe_sql_rejected", status_code=400)

    cte_names: set[str] = set()
    for cte in root.find_all(exp.CTE):
        alias = cte.alias_or_name
        if alias:
            cte_names.add(alias.lower())

    tables = list(root.find_all(exp.Table))
    if len(tables) > 3:
        raise ValidationRejectedError("Too many table references in query.", code="unsafe_sql_rejected", status_code=400)
    if len(list(root.find_all(exp.Join))) > 2:
        raise ValidationRejectedError("Too many joins in query.", code="unsafe_sql_rejected", status_code=400)

    for table in tables:
        if not isinstance(table.this, exp.Identifier):
            raise ValidationRejectedError("Only plain table identifier 'dataset' is allowed.", code="unsafe_sql_rejected", status_code=400)
        if table.db or table.catalog:
            raise ValidationRejectedError("External schemas or catalogs are forbidden.", code="unsafe_sql_rejected", status_code=400)
        tname = table.name.lower()
        if tname != "dataset" and tname not in cte_names:
            raise ValidationRejectedError(
                f"Only table 'dataset' may be queried (found '{table.name}').",
                code="unsafe_sql_rejected",
                status_code=400,
            )

    for func in root.find_all(exp.Func):
        fname = (func.sql_name() or "").lower()
        if isinstance(func, exp.Anonymous):
            fname = func.name.lower()
        if not fname or fname not in ALLOWED_SQL_FUNCTIONS:
            raise ValidationRejectedError(
                f"SQL function '{fname or func.__class__.__name__}' is not on the read-only allowlist.",
                code="unsafe_sql_rejected",
                status_code=400,
            )

    # Enforce capped LIMIT on the outermost query node
    existing_limit = root.args.get("limit")
    if isinstance(existing_limit, exp.Limit) and isinstance(existing_limit.expression, exp.Literal):
        try:
            requested_limit = int(existing_limit.expression.this)
        except ValueError:
            requested_limit = max_rows
        if requested_limit <= 0 or requested_limit > max_rows:
            root.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
    else:
        root.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))

    return root.sql(dialect="duckdb")


def run_sandboxed_duckdb_query(
    frame: Any,
    sql_query: str,
    settings: Settings,
) -> dict[str, Any]:
    """Execute an AST-validated read-only SQL query against an isolated in-memory DuckDB instance."""
    duckdb, _, _, _ = _require_analytics_packages()
    safe_sql = validate_and_rewrite_readonly_sql(sql_query, max_rows=settings.analyze_duckdb_max_result_rows)
    conn = duckdb.connect(database=":memory:")
    timer: threading.Timer | None = None
    try:
        conn.execute("SET threads = 1")
        conn.execute(f"SET memory_limit = '{settings.analyze_duckdb_memory_limit}'")
        conn.execute("SET max_temp_directory_size = '0B'")
        conn.execute("SET enable_external_access = false")
        conn.execute("SET allow_unsigned_extensions = false")
        conn.execute("SET allow_community_extensions = false")
        conn.execute("SET autoinstall_known_extensions = false")
        conn.execute("SET autoload_known_extensions = false")
        conn.execute("SET lock_configuration = true")
        conn.register("dataset", frame)

        timed_out = False

        def _interrupt() -> None:
            nonlocal timed_out
            timed_out = True
            conn.interrupt()

        timer = threading.Timer(settings.analyze_duckdb_timeout_seconds, _interrupt)
        timer.daemon = True
        timer.start()

        cursor = conn.execute(safe_sql)
        columns = [desc[0] for desc in (cursor.description or [])]
        rows = cursor.fetchmany(settings.analyze_duckdb_max_result_rows)
        if timed_out:
            raise ValidationRejectedError("Query exceeded DuckDB execution time limit.", code="query_timeout", status_code=408)

        records = [
            {col: _serialize_scalar(val) for col, val in zip(columns, row)}
            for row in rows
        ]
        return {
            "sql": safe_sql,
            "columns": columns,
            "rows": records,
            "returned_rows": len(records),
        }
    except ValidationRejectedError:
        raise
    except duckdb.InterruptException as exc:
        raise ValidationRejectedError("Query exceeded DuckDB execution time limit.", code="query_timeout", status_code=408) from exc
    except duckdb.Error as exc:
        raise ValidationRejectedError(f"DuckDB query failed ({exc.__class__.__name__}).", code="duckdb_query_error", status_code=400) from exc
    finally:
        if timer is not None:
            timer.cancel()
        conn.close()


def _serialize_scalar(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _coerce_numeric_series(series: Any) -> Any:
    _, pd, _, _ = _require_analytics_packages()
    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")
    if series.dtype == object or pd.api.types.is_string_dtype(series):
        cleaned = series.astype(str).str.replace(r"[\$,₹€£\s]", "", regex=True)
        parsed = pd.to_numeric(cleaned, errors="coerce")
        non_empty = int(series.dropna().astype(str).str.strip().ne("").sum())
        if non_empty > 0 and parsed.notna().sum() / non_empty >= 0.7:
            return parsed
    return None


def compute_deterministic_profile(frame: Any) -> dict[str, Any]:
    """Compute deterministic summary metrics using Pandas without LLM code execution."""
    numeric_summary: dict[str, dict[str, float | int]] = {}
    categorical_summary: dict[str, dict[str, Any]] = {}
    missing_counts = {str(col): int(frame[col].isna().sum()) for col in frame.columns}

    for col in frame.columns:
        col_name = str(col)
        num_series = _coerce_numeric_series(frame[col])
        if num_series is not None and num_series.notna().any():
            numeric_summary[col_name] = {
                "count": int(num_series.notna().sum()),
                "sum": round(float(num_series.sum()), 4),
                "mean": round(float(num_series.mean()), 4),
                "median": round(float(num_series.median()), 4),
                "min": round(float(num_series.min()), 4),
                "max": round(float(num_series.max()), 4),
            }
        else:
            vc = frame[col].dropna().astype(str).value_counts().head(5)
            categorical_summary[col_name] = {
                "unique_count": int(frame[col].nunique(dropna=True)),
                "top_values": {str(k): int(v) for k, v in vc.items()},
            }

    return {
        "row_count": int(len(frame)),
        "column_count": int(len(frame.columns)),
        "columns": [str(c) for c in frame.columns],
        "missing_counts": missing_counts,
        "numeric_summary": numeric_summary,
        "categorical_summary": categorical_summary,
    }


def _build_question_answer(frame: Any, profile: dict[str, Any], question: str) -> str:
    q = question.strip().lower()
    lines = [
        f"Dataset contains {profile['row_count']} rows and {profile['column_count']} columns ({', '.join(profile['columns'])})."
    ]
    numeric = profile["numeric_summary"]
    categorical = profile["categorical_summary"]

    matched_cols = [col for col in profile["columns"] if col.lower() in q or col.lower().replace("_", " ") in q]
    target_numeric = [c for c in matched_cols if c in numeric] or list(numeric.keys())[:5]
    target_cat = [c for c in matched_cols if c in categorical] or list(categorical.keys())[:3]

    if any(word in q for word in ("sum", "total", "revenue", "amount", "spend", "cost")) and target_numeric:
        for col in target_numeric:
            stats = numeric[col]
            lines.append(f"- {col}: total={stats['sum']:,.2f}, mean={stats['mean']:,.2f}, min={stats['min']:,.2f}, max={stats['max']:,.2f}")
    elif any(word in q for word in ("average", "mean", "median", "min", "max")) and target_numeric:
        for col in target_numeric:
            stats = numeric[col]
            lines.append(f"- {col}: mean={stats['mean']:,.2f}, median={stats['median']:,.2f}, min={stats['min']:,.2f}, max={stats['max']:,.2f}")
    else:
        for col in target_numeric:
            stats = numeric[col]
            lines.append(f"- Numeric column '{col}': count={stats['count']}, sum={stats['sum']:,.2f}, mean={stats['mean']:,.2f}, range=[{stats['min']:,.2f}, {stats['max']:,.2f}]")
        for col in target_cat:
            info = categorical[col]
            top_preview = ", ".join(f"{k} ({v})" for k, v in list(info["top_values"].items())[:3])
            lines.append(f"- Categorical column '{col}': {info['unique_count']} distinct values" + (f" (top: {top_preview})" if top_preview else ""))

    if re.search(r"\b(count|how many)\b", q) and not matched_cols:
        lines.append(f"- Total row count: {len(frame)}")

    return "\n".join(lines)


def analyze_tabular_bytes(
    raw: bytes,
    ext: str,
    filename: str,
    question: str,
    settings: Settings,
    sql_query: str | None = None,
) -> dict[str, Any]:
    """Load validated CSV/XLSX bytes and execute deterministic Pandas + optional DuckDB SQL analysis."""
    _, pd, _, _ = _require_analytics_packages()
    if ext == ".csv":
        frame = pd.read_csv(io.BytesIO(raw), nrows=settings.analyze_max_rows)
    elif ext == ".xlsx":
        frame = pd.read_excel(io.BytesIO(raw), nrows=settings.analyze_max_rows)
    else:
        raise ValidationRejectedError("Analytics currently accepts CSV and XLSX datasets.", code="unsupported_file_type", status_code=415)

    if frame.empty or len(frame.columns) == 0:
        raise ValidationRejectedError("The dataset has no readable rows or columns.", code="empty_dataset", status_code=422)
    if frame.shape[1] > settings.analyze_max_cols:
        raise ValidationRejectedError(
            f"Dataset has more than {settings.analyze_max_cols} columns.",
            code="too_many_columns",
            status_code=422,
        )

    profile = compute_deterministic_profile(frame)
    query_result: dict[str, Any] | None = None
    if sql_query is not None and sql_query.strip():
        query_result = run_sandboxed_duckdb_query(frame, sql_query, settings)
        answer = f"Executed validated read-only DuckDB query returning {query_result['returned_rows']} row(s)."
    else:
        answer = _build_question_answer(frame, profile, question)

    return {
        "filename": filename,
        "question": question.strip(),
        "answer": answer[:12000],
        "row_count": profile["row_count"],
        "column_count": profile["column_count"],
        "columns": profile["columns"],
        "preview": json.loads(frame.head(8).to_json(orient="records", date_format="iso")),
        "profile": profile,
        "query_result": query_result,
        "truncated": len(frame) >= settings.analyze_max_rows,
        "engine": "Deterministic Pandas + Sandboxed DuckDB",
        "model": "none (deterministic)",
        "disclaimer": "Deterministic computation over uploaded rows (no arbitrary LLM code execution).",
    }

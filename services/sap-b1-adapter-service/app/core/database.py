"""
SQL Server database operations
"""
import time
import logging
from typing import Any, Optional
from datetime import datetime, date

import pyodbc

from app.settings import Settings as _Settings

_s = _Settings()
DRIVER = _s.mssql_driver
DST_SERVER = _s.dst_server
DST_DB = _s.dst_db
DST_USER = _s.dst_user
DST_PWD = _s.dst_password
DST_TRUSTED = _s.dst_trusted
MAX_RETRIES = 3
RETRY_DELAY = 2


logger = logging.getLogger(__name__)


class DatabaseError(Exception):
    """Custom database error with JSON-serializable details"""
    def __init__(self, message: str, error_code: str, details: Optional[dict] = None):
        self.message = message
        self.error_code = error_code
        self.details = details or {}
        super().__init__(self.message)

    def to_json(self):
        """Convert error to JSON-serializable dict"""
        return {
            "error": True,
            "error_code": self.error_code,
            "message": self.message,
            "details": self.details,
            "timestamp": datetime.now().isoformat()
        }


def build_connection_string(login_timeout: int = 30) -> str:
    """ODBC connection string for the ReportingDB (shared by connect_sql and check_db)."""
    # Build proper connection string
    if DST_TRUSTED:
        connection_string = (
            f"DRIVER={{{DRIVER}}};"
            f"SERVER={DST_SERVER};"
            f"DATABASE={DST_DB};"
            "Trusted_Connection=yes;"
            f"Connection Timeout={login_timeout};"
            f"Login Timeout={login_timeout};"
            "TrustServerCertificate=yes;"
            "MARS_Connection=yes;"  # ODBC keyword; ODBC Driver 18.7+ rejects the ADO.NET "MultipleActiveResultSets"
        )
    else:
        connection_string = (
            f"DRIVER={{{DRIVER}}};"
            f"SERVER={DST_SERVER};"
            f"DATABASE={DST_DB};"
            f"UID={DST_USER};"
            f"PWD={DST_PWD};"
            "Encrypt=no;"
            f"Connection Timeout={login_timeout};"
            f"Login Timeout={login_timeout};"
            "TrustServerCertificate=yes;"
            "MARS_Connection=yes;"  # ODBC keyword; ODBC Driver 18.7+ rejects the ADO.NET "MultipleActiveResultSets"
        )

    return connection_string


def connect_sql(retry_count: int = 0):
    """Connect to SQL Server with proper connection string and retry logic"""
    connection_string = build_connection_string()

    try:
        conn = pyodbc.connect(connection_string, autocommit=False)
        logger.info(f"Database connection established to {DST_SERVER}/{DST_DB}")
        return conn

    except (pyodbc.OperationalError, pyodbc.InterfaceError) as e:
        error_msg = str(e)

        # Check for timeout errors
        if "Login timeout expired" in error_msg or "HYT00" in error_msg:
            if retry_count < MAX_RETRIES:
                logger.warning(
                    f"Connection timeout, retrying in {RETRY_DELAY}s... "
                    f"(attempt {retry_count + 1}/{MAX_RETRIES})"
                )
                time.sleep(RETRY_DELAY)
                return connect_sql(retry_count + 1)
            else:
                logger.error(
                    f"Database connection failed after {MAX_RETRIES} retries: {error_msg}"
                )
                raise DatabaseError(
                    message="Database connection timeout - server not responding",
                    error_code="DB_CONNECTION_TIMEOUT",
                    details={
                        "server": DST_SERVER,
                        "database": DST_DB,
                        "retry_attempts": MAX_RETRIES,
                        "troubleshooting": [
                            "Check if SQL Server is running",
                            "Verify server address and port (default: 1433)",
                            "Check firewall allows SQL Server connections",
                            "Verify network connectivity to server"
                        ]
                    }
                )

        # Check for authentication errors (18456 = Login failed, 28000 = SQLSTATE)
        if "Login failed" in error_msg or "28000" in error_msg or "18456" in error_msg:
            logger.error(f"Authentication failed: {error_msg}")
            raise DatabaseError(
                message="Database authentication failed - invalid credentials",
                error_code="DB_AUTH_FAILED",
                details={
                    "server": DST_SERVER,
                    "database": DST_DB,
                    "username": DST_USER,
                    "troubleshooting": [
                        "Verify username and password are correct",
                        "Check if SQL Server authentication is enabled",
                        "Ensure user has access to the database"
                    ]
                }
            )

        # Check for server not found errors
        if "SQL Server does not exist" in error_msg or "08001" in error_msg:
            logger.error(f"Server not found: {error_msg}")
            raise DatabaseError(
                message="Database server not found or not accessible",
                error_code="DB_SERVER_NOT_FOUND",
                details={
                    "server": DST_SERVER,
                    "troubleshooting": [
                        "Verify server address is correct",
                        "Check if server is online",
                        "Ensure SQL Server Browser service is running (for named instances)"
                    ]
                }
            )

        # Generic operational error
        logger.error(f"Database operational error: {error_msg}")
        raise DatabaseError(
            message="Database connection failed",
            error_code="DB_CONNECTION_ERROR",
            details={
                "server": DST_SERVER,
                "database": DST_DB,
                "raw_error": error_msg[:200]
            }
        )

    except Exception as e:
        logger.error(f"Unexpected database error: {e}")
        raise DatabaseError(
            message="Unexpected database error occurred",
            error_code="DB_UNEXPECTED_ERROR",
            details={
                "error_type": type(e).__name__,
                "raw_error": str(e)[:200]
            }
        )


def coerce_value(value):
    """
    Normalize values coming from SAP Service Layer
    so pyodbc can safely insert them into SQL Server.
    """
    if value is None:
        return None

    # Convert ISO datetime strings -> datetime
    if isinstance(value, str):
        try:
            # Example: "2024-10-12T00:00:00"
            if "T" in value:
                return datetime.fromisoformat(value.replace("Z", ""))
            # Example: "2024-10-12"
            if len(value) == 10 and value[4] == "-" and value[7] == "-":
                return date.fromisoformat(value)
        except Exception:
            return value

    return value


def infer_sql_type(py_sample: Any) -> str:
    """Infer SQL Server type from Python value"""
    if py_sample is None:
        return "NVARCHAR(4000)"
    if isinstance(py_sample, int):
        return "BIGINT"
    if isinstance(py_sample, float):
        return "FLOAT"
    if isinstance(py_sample, bool):
        return "BIT"
    if isinstance(py_sample, datetime):
        return "DATETIME2(3)"
    if isinstance(py_sample, date):
        return "DATE"
    return "NVARCHAR(MAX)"


def ensure_table(cur, schema: str, table: str, col_names: list, col_types: list):
    """Create table if it doesn't exist."""
    cur.execute("""
        SELECT 1 FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ?
    """, (schema, table))
    if not cur.fetchone():
        cols_sql = ", ".join(f"[{n}] {t}" for n, t in zip(col_names, col_types))
        cur.execute(f"CREATE TABLE [{schema}].[{table}] ({cols_sql});")


def _ensure_columns(cur, schema: str, table: str, col_names: list, col_types: list):
    """Add any columns that are missing from an existing table (append-mode schema evolution)."""
    for col, typ in zip(col_names, col_types):
        cur.execute(
            "SELECT 1 FROM sys.columns WHERE object_id = OBJECT_ID(?) AND name = ?",
            (f"[{schema}].[{table}]", col),
        )
        if not cur.fetchone():
            cur.execute(f"ALTER TABLE [{schema}].[{table}] ADD [{col}] {typ} NULL")
            logger.info("Added column [%s] to %s.%s", col, schema, table)


def create_placeholder_table(schema: str, table: str):
    """
    Create an empty destination table immediately when a query is defined,
    so the table is visible in the DB before the first sync runs.
    No-op if the table already exists or dst_table is EXCEL.
    """
    if not table or table.strip().upper() == "EXCEL":
        return
    conn = connect_sql()
    try:
        cur = conn.cursor()
        cur.execute(f"""
            IF NOT EXISTS (
                SELECT 1 FROM INFORMATION_SCHEMA.TABLES
                WHERE TABLE_SCHEMA = '{schema}' AND TABLE_NAME = '{table}'
            )
            CREATE TABLE [{schema}].[{table}] ([_placeholder] BIT NULL)
        """)
        conn.commit()
        logger.info("Placeholder table created: [%s].[%s]", schema, table)
    except Exception:
        conn.rollback()
        logger.exception("Failed to create placeholder table %s.%s", schema, table)
        raise
    finally:
        conn.close()


def insert_rows(cur, schema: str, table: str, col_names: list, rows: list):
    """Insert rows into table using fast_executemany"""
    placeholders = ", ".join("?" for _ in col_names)
    col_sql = ", ".join(f"[{c}]" for c in col_names)
    sql = f"INSERT INTO [{schema}].[{table}] ({col_sql}) VALUES ({placeholders});"
    cur.fast_executemany = True
    cur.executemany(sql, rows)


def _get_max_id(cur, schema: str, table: str) -> int:
    """Return MAX(id) from table, or 0 if table doesn't exist / is empty."""
    try:
        cur.execute(f"SELECT MAX(id) FROM [{schema}].[{table}]")
        val = cur.fetchone()[0]
        return val if val is not None else 0
    except Exception:
        return 0


def write_to_sql_server(
    rows: list[dict],
    table: str,
    schema: str,
    load_mode: str,
):
    """
    Write rows to SQL Server table.
    If the result set has no 'id' column, a sequential id is injected
    (append mode continues from the current MAX(id) in the target table).
    """
    if not rows:
        return

    col_names = list(rows[0].keys())
    has_id = any(k.lower() == "id" for k in col_names)

    conn = connect_sql()
    try:
        cur = conn.cursor()

        # Inject sequential id when query result has none
        if not has_id:
            if load_mode == "append":
                start = _get_max_id(cur, schema, table) + 1
            else:
                start = 1
            rows = [{"id": start + i, **r} for i, r in enumerate(rows)]
            col_names = list(rows[0].keys())

        # Matrix for pyodbc executemany
        rows_matrix = [
            tuple(coerce_value(r.get(col)) for col in col_names)
            for r in rows
        ]

        # Infer SQL types from first row
        col_types = [infer_sql_type(v) for v in rows_matrix[0]]

        if load_mode == "replace":
            # Drop and recreate — always gives the exact schema from SAP B1,
            # also removes the _placeholder column created at query-definition time.
            cur.execute(f"""
                IF OBJECT_ID('[{schema}].[{table}]', 'U') IS NOT NULL
                DROP TABLE [{schema}].[{table}]
            """)
            cols_sql = ", ".join(f"[{n}] {t}" for n, t in zip(col_names, col_types))
            cur.execute(f"CREATE TABLE [{schema}].[{table}] ({cols_sql});")
        else:
            # Append — create if missing, then add any new columns from SAP B1.
            ensure_table(cur, schema, table, col_names, col_types)
            _ensure_columns(cur, schema, table, col_names, col_types)

        # Insert
        insert_rows(cur, schema, table, col_names, rows_matrix)

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _add_column_if_missing(cur, table: str, col: str, col_type: str):
    """Add a column to a table only if it doesn't already exist."""
    cur.execute(
        "SELECT COUNT(*) FROM sys.columns "
        "WHERE object_id = OBJECT_ID(?) AND name = ?",
        (f"dbo.{table}", col),
    )
    if cur.fetchone()[0] == 0:
        cur.execute(f"ALTER TABLE dbo.[{table}] ADD [{col}] {col_type}")
        logger.info("Added column %s.%s", table, col)


def migrate_schema():
    """
    Idempotent schema migration — adds any columns missing from wrk_QueryDef
    and logs_SyncJobs that the current code requires.
    Safe to run on every startup.
    """
    _wrk_cols = [
        ("created_by",                "NVARCHAR(100)  NULL"),
        ("updated_by",                "NVARCHAR(100)  NULL"),
        ("updated_at",                "DATETIME2      NULL"),
        ("sql_b1_comp_base_query",    "NVARCHAR(MAX)  NULL"),
        ("sql_b1_comp_extra_options", "NVARCHAR(MAX)  NULL"),
        ("service_name",              "NVARCHAR(200)  NULL"),
        ("base_table",                "NVARCHAR(200)  NULL"),
        ("description",               "NVARCHAR(MAX)  NULL"),
        ("is_active",                 "BIT            NOT NULL DEFAULT 1"),
    ]
    _jobs_cols = [
        ("sync_type",     "NVARCHAR(20)   NULL"),
        ("username",      "NVARCHAR(200)  NULL"),
        ("rows_written",  "INT            NULL"),
        ("error_message", "NVARCHAR(MAX)  NULL"),
        ("finished_at",   "DATETIME2      NULL"),
    ]

    try:
        conn = connect_sql()
        try:
            cur = conn.cursor()
            for col, col_type in _wrk_cols:
                _add_column_if_missing(cur, "wrk_QueryDef", col, col_type)
            for col, col_type in _jobs_cols:
                _add_column_if_missing(cur, "logs_SyncJobs", col, col_type)

            # Ensure base_table is nullable (may have been created NOT NULL)
            cur.execute("""
                IF EXISTS (
                    SELECT 1 FROM sys.columns
                    WHERE object_id = OBJECT_ID('dbo.wrk_QueryDef')
                      AND name = 'base_table'
                      AND is_nullable = 0
                )
                ALTER TABLE dbo.wrk_QueryDef ALTER COLUMN base_table NVARCHAR(255) NULL
            """)
            # Normalize empty base_table → NULL (required for FK)
            cur.execute(
                "UPDATE dbo.wrk_QueryDef SET base_table = NULL WHERE base_table = ''"
            )

            # UNIQUE constraint on wrk_TableDesc.table_name (prerequisite for FK)
            cur.execute("""
                IF NOT EXISTS (
                    SELECT 1 FROM sys.indexes
                    WHERE object_id = OBJECT_ID('dbo.wrk_TableDesc')
                      AND name = 'UQ_wrk_TableDesc_table_name'
                )
                ALTER TABLE dbo.wrk_TableDesc
                    ADD CONSTRAINT UQ_wrk_TableDesc_table_name UNIQUE (table_name)
            """)

            # FK: wrk_QueryDef.base_table → wrk_TableDesc.table_name
            cur.execute("""
                IF NOT EXISTS (
                    SELECT 1 FROM sys.foreign_keys
                    WHERE name = 'FK_wrk_QueryDef_base_table'
                )
                ALTER TABLE dbo.wrk_QueryDef
                    ADD CONSTRAINT FK_wrk_QueryDef_base_table
                    FOREIGN KEY (base_table)
                    REFERENCES dbo.wrk_TableDesc (table_name)
            """)

            conn.commit()
            logger.info("Schema migration completed")
        except Exception:
            conn.rollback()
            logger.exception("Schema migration failed (non-fatal)")
        finally:
            conn.close()
    except Exception:
        logger.exception("Could not connect for schema migration (non-fatal)")


def log_job_start(cur, endpoint: str, sql_code: str, table: str,
                  username: str | None = None, sync_type: str = 'sync') -> int:
    """Log sync job start and return job_id"""
    cur.execute("""
        INSERT INTO dbo.logs_SyncJobs
            (endpoint, started_at, status, source_query, target_table, username, sync_type)
        OUTPUT INSERTED.job_id
        VALUES
            (?, SYSDATETIME(), 'RUNNING', ?, ?, ?, ?)
    """, (endpoint, sql_code, table, username, sync_type))
    return cur.fetchone()[0]


def log_job_end(
    cur,
    job_id: int,
    status: str,
    rows_written: int | None = None,
    error: str | None = None
):
    """Log sync job completion"""
    cur.execute("""
        UPDATE dbo.logs_SyncJobs
        SET finished_at = SYSDATETIME(),
            status = ?,
            rows_written = ?,
            error_message = ?
        WHERE job_id = ?
    """, (status, rows_written, error, job_id))


_DB_CHECK_TTL_S = 10.0
_db_check_cache: tuple[float, bool] = (0.0, False)


def check_db(timeout: int = 3) -> bool:
    """Cheap liveness check for /sap/health: connect + SELECT 1, cached for 10 s.

    Never raises; the error is logged here, not returned (health is unauthenticated).
    """
    global _db_check_cache
    now = time.monotonic()
    if now - _db_check_cache[0] < _DB_CHECK_TTL_S:
        return _db_check_cache[1]
    ok = False
    try:
        conn = pyodbc.connect(build_connection_string(login_timeout=timeout), timeout=timeout, autocommit=True)
        try:
            ok = conn.execute("SELECT 1").fetchone()[0] == 1
        finally:
            conn.close()
    except Exception as e:
        logger.error(f"Health DB check failed: {e}")
    _db_check_cache = (now, ok)
    return ok

"""Locked DuckDB connections: external file and extension access disabled before queries.

An immutable trusted database is still required; these controls are not a native-code
sandbox and do not establish source authenticity.
"""
from pathlib import Path
import duckdb

CONFIG = {
    "enable_external_access": "false",
    "memory_limit": "512MB",
    "threads": "2",
    "max_temp_directory_size": "0B",
    "autoinstall_known_extensions": "false",
    "autoload_known_extensions": "false",
}


def lock_utc(con):
    # DuckDB's TimeZone is a session setting, not an accepted initial config
    # key on the pinned version. External access and extensions are already
    # disabled at connection creation. Execute only these constant SETs
    # before any source query, then freeze the configuration.
    try:
        con.execute("SET TimeZone = 'UTC'")
        con.execute("SET lock_configuration = true")
        # Query only the system catalog's built-in setting reader after
        # locking, not an imported macro or user-defined relation.
        effective = con.execute(
            "select system.main.current_setting('TimeZone'), "
            "system.main.current_setting('lock_configuration'), "
            "system.main.current_setting('enable_external_access'), "
            "system.main.current_setting('autoload_known_extensions'), "
            "system.main.current_setting('autoinstall_known_extensions')"
        ).fetchone()
        if effective != ("UTC", True, False, False, False):
            raise RuntimeError("failed to establish locked UTC DuckDB settings")
        return con
    except BaseException:
        con.close()
        raise


def connect(snapshot_db: Path, *, read_only: bool = True) -> duckdb.DuckDBPyConnection:
    return lock_utc(duckdb.connect(str(snapshot_db), read_only=read_only, config=CONFIG.copy()))


def reject_user_macros(con):
    # Qualify the trusted native catalog function so a user macro of the same
    # name in the imported catalog cannot hide itself. The system catalog's
    # own built-in macros have internal=true.
    if con.execute("select count(*) from system.main.duckdb_functions() "
                   "where not internal and function_type in ('macro','table_macro')").fetchone()[0]:
        raise ValueError("imported warehouse has user-defined macros")


def require_native_table(con, schema, table):
    # Raw and operational sources queried prior to contract validation must
    # be physical stored records, not computed views or generated columns.
    found = con.execute("select count(*) from system.main.duckdb_tables() where "
                        "schema_name=? and table_name=? and not internal", [schema, table]).fetchone()[0]
    if found != 1:
        raise ValueError("required warehouse relation is not a native base table")
    if con.execute("select count(*) from system.main.duckdb_columns() where "
                   "schema_name=? and table_name=? and is_generated", [schema, table]).fetchone()[0]:
        raise ValueError("required warehouse relation has generated columns")

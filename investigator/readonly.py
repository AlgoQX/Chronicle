"""Read-only access to an incident snapshot.

The guarantee does not rest on parsing SQL. DuckDB itself enforces it:
- read_only=True: the database file cannot be modified (INSERT/UPDATE/CREATE/DROP fail)
- enable_external_access=false: no file reads/writes, COPY, ATTACH, httpfs or extension loading
- lock_configuration=true: the query cannot switch those settings back
The snapshot file is also chmod 0444, and it is a copy: the live warehouse is never opened.
"""
from __future__ import annotations

from pathlib import Path

import duckdb


def connect(snapshot_db: Path) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(snapshot_db), read_only=True, config={
        "enable_external_access": "false",
        "memory_limit": "512MB",
        "threads": "2",
        "max_temp_directory_size": "0B",
        "lock_configuration": "true",
        "autoinstall_known_extensions": "false",
        "autoload_known_extensions": "false",
    })

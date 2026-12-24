import sqlite3


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: str) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        conn.execute("""
            CREATE TABLE IF NOT EXISTS managed_devices (
                mac TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                schedule TEXT NOT NULL,
                override TEXT,
                applied INTEGER NOT NULL DEFAULT 0,
                removed INTEGER NOT NULL DEFAULT 0,
                person TEXT NOT NULL DEFAULT ''
            )
        """)


def get_setting(db_path: str, key: str) -> str | None:
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
    return row["value"] if row else None


def set_setting(db_path: str, key: str, value: str) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


def get_managed_devices(db_path: str) -> list[dict]:
    with _connect(db_path) as conn:
        rows = conn.execute("SELECT * FROM managed_devices ORDER BY rowid").fetchall()
    return [dict(row) for row in rows]


def add_managed_device(
    db_path: str, mac: str, name: str, schedule: str, person: str = ""
) -> None:
    # 移除后还没来得及解除就又加回来：保留 applied，只撤销移除标记。
    with _connect(db_path) as conn:
        conn.execute(
            "INSERT INTO managed_devices (mac, name, schedule, person) "
            "VALUES (?, ?, ?, ?) ON CONFLICT(mac) DO UPDATE SET "
            "name = excluded.name, person = excluded.person, removed = 0",
            (mac, name, schedule, person),
        )


def update_managed_device(db_path: str, mac: str, column: str, value) -> None:
    """只改一列：网页线程和采集线程各写各的列，不会互相覆盖。"""
    if column not in ("name", "schedule", "override", "applied", "removed", "person"):
        raise ValueError(column)
    with _connect(db_path) as conn:
        conn.execute(
            f"UPDATE managed_devices SET {column} = ? WHERE mac = ?", (value, mac)
        )


def delete_removed_device(db_path: str, mac: str) -> None:
    with _connect(db_path) as conn:
        conn.execute(
            "DELETE FROM managed_devices WHERE mac = ? AND removed = 1", (mac,)
        )

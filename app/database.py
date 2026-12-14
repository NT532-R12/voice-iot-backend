"""Database persistence layer supporting PostgreSQL (production/k0s) and SQLite (local/tests)."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any, Optional

from app.schemas import (
    AutomationRules,
    BenchmarkRecord,
    DeviceStatusPayload,
    TelemetryPayload,
    utc_now_iso,
)

_PG_INSERT_RETURNING_ID_RE = re.compile(
    r"^\s*INSERT\s+INTO\s+(telemetry|benchmarks|users)\b",
    re.IGNORECASE,
)


class _PgCompatCursor:
    def __init__(self, cur: Any, lastrowid: Optional[int] = None) -> None:
        self._cur = cur
        self.lastrowid = lastrowid

    def fetchone(self) -> Any:
        return self._cur.fetchone()

    def fetchall(self) -> list[Any]:
        return self._cur.fetchall()


class _PgCompatConn:
    """Thin sqlite3-compatible wrapper around a psycopg3 connection."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    def __enter__(self) -> "_PgCompatConn":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        try:
            if exc_type is None:
                self._conn.commit()
            else:
                self._conn.rollback()
        finally:
            self._conn.close()

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _PgCompatCursor:
        pg_sql = sql.replace("?", "%s")
        wants_id = bool(_PG_INSERT_RETURNING_ID_RE.match(pg_sql)) and "RETURNING" not in pg_sql.upper()
        if wants_id:
            pg_sql = f"{pg_sql.rstrip().rstrip(';')} RETURNING id"
        cur = self._conn.execute(pg_sql, params)
        lastrowid: Optional[int] = None
        if wants_id:
            row = cur.fetchone()
            if row is not None:
                lastrowid = int(row["id"])
        return _PgCompatCursor(cur, lastrowid=lastrowid)


class Database:
    """Thread-safe DB wrapper using PostgreSQL when DATABASE_URL is set, else SQLite."""

    def __init__(self, db_path: str, database_url: str = "") -> None:
        self.db_path = db_path
        self.database_url = database_url.strip()
        self.is_postgres = self.database_url.startswith(("postgres://", "postgresql://"))
        if self.is_postgres:
            import psycopg

            self.integrity_errors: tuple[type[BaseException], ...] = (
                sqlite3.IntegrityError,
                psycopg.IntegrityError,
            )
            self._init_postgres_schema_with_retry()
        else:
            self.integrity_errors = (sqlite3.IntegrityError,)
            if db_path != ":memory:":
                Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            self._init_schema()

    def _connect(self) -> Any:
        if self.is_postgres:
            import psycopg
            from psycopg.rows import dict_row

            conn = psycopg.connect(self.database_url, row_factory=dict_row)
            return _PgCompatConn(conn)
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_postgres_schema_with_retry(self, retries: int = 10, delay_sec: float = 2.0) -> None:
        last_exc: Optional[BaseException] = None
        for attempt in range(retries):
            try:
                self._init_postgres_schema()
                return
            except Exception as exc:
                last_exc = exc
                if attempt + 1 < retries:
                    time.sleep(delay_sec)
        if last_exc is not None:
            raise last_exc

    def _init_postgres_schema(self) -> None:
        statements = [
            """
            CREATE TABLE IF NOT EXISTS telemetry (
                id BIGSERIAL PRIMARY KEY,
                device_id TEXT NOT NULL,
                temperature DOUBLE PRECISION NOT NULL,
                humidity DOUBLE PRECISION NOT NULL,
                light_lux DOUBLE PRECISION,
                timestamp TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_telemetry_dev_ts ON telemetry(device_id, id DESC)",
            """
            CREATE TABLE IF NOT EXISTS device_status (
                device_id TEXT PRIMARY KEY,
                fan INTEGER NOT NULL,
                led INTEGER NOT NULL,
                auto_mode INTEGER NOT NULL,
                inference_mode TEXT NOT NULL,
                online INTEGER NOT NULL,
                source TEXT NOT NULL,
                timestamp TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS automation_rules (
                device_id TEXT PRIMARY KEY,
                enabled INTEGER NOT NULL,
                temp_high_c DOUBLE PRECISION NOT NULL,
                temp_low_c DOUBLE PRECISION NOT NULL,
                light_low_lux DOUBLE PRECISION NOT NULL,
                light_high_lux DOUBLE PRECISION NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS command_logs (
                command_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                action TEXT NOT NULL,
                target TEXT,
                value INTEGER,
                source TEXT NOT NULL,
                status TEXT NOT NULL,
                reason TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS voice_logs (
                id BIGSERIAL PRIMARY KEY,
                device_id TEXT NOT NULL,
                transcript TEXT NOT NULL,
                language TEXT NOT NULL,
                intent TEXT NOT NULL,
                confidence DOUBLE PRECISION NOT NULL,
                executed INTEGER NOT NULL,
                inference_mode TEXT NOT NULL,
                inference_latency_ms DOUBLE PRECISION NOT NULL,
                response_text TEXT NOT NULL,
                raw_json TEXT NOT NULL,
                timestamp TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS benchmarks (
                id BIGSERIAL PRIMARY KEY,
                device_id TEXT NOT NULL,
                inference_mode TEXT NOT NULL,
                language TEXT NOT NULL,
                transcript TEXT NOT NULL,
                intent TEXT NOT NULL,
                success INTEGER NOT NULL,
                inference_latency_ms DOUBLE PRECISION NOT NULL,
                e2e_latency_ms DOUBLE PRECISION NOT NULL,
                cpu_percent DOUBLE PRECISION NOT NULL,
                memory_mb DOUBLE PRECISION NOT NULL,
                network_bytes INTEGER NOT NULL,
                notes TEXT NOT NULL,
                timestamp TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS users (
                id BIGSERIAL PRIMARY KEY,
                email TEXT NOT NULL UNIQUE,
                username TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS user_sessions (
                token_hash TEXT PRIMARY KEY,
                user_id BIGINT NOT NULL REFERENCES users(id),
                expires_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_user_sessions_user ON user_sessions(user_id)",
        ]
        with self._connect() as conn:
            for stmt in statements:
                conn.execute(stmt)

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS telemetry (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL,
                    temperature REAL NOT NULL,
                    humidity REAL NOT NULL,
                    light_lux REAL,
                    timestamp TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_telemetry_dev_ts
                    ON telemetry(device_id, id DESC);

                CREATE TABLE IF NOT EXISTS device_status (
                    device_id TEXT PRIMARY KEY,
                    fan INTEGER NOT NULL,
                    led INTEGER NOT NULL,
                    auto_mode INTEGER NOT NULL,
                    inference_mode TEXT NOT NULL,
                    online INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS automation_rules (
                    device_id TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL,
                    temp_high_c REAL NOT NULL,
                    temp_low_c REAL NOT NULL,
                    light_low_lux REAL NOT NULL,
                    light_high_lux REAL NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS command_logs (
                    command_id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target TEXT,
                    value INTEGER,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reason TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS voice_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL,
                    transcript TEXT NOT NULL,
                    language TEXT NOT NULL,
                    intent TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    executed INTEGER NOT NULL,
                    inference_mode TEXT NOT NULL,
                    inference_latency_ms REAL NOT NULL,
                    response_text TEXT NOT NULL,
                    raw_json TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS benchmarks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device_id TEXT NOT NULL,
                    inference_mode TEXT NOT NULL,
                    language TEXT NOT NULL,
                    transcript TEXT NOT NULL,
                    intent TEXT NOT NULL,
                    success INTEGER NOT NULL,
                    inference_latency_ms REAL NOT NULL,
                    e2e_latency_ms REAL NOT NULL,
                    cpu_percent REAL NOT NULL,
                    memory_mb REAL NOT NULL,
                    network_bytes INTEGER NOT NULL,
                    notes TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    username TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS user_sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id),
                    expires_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_user_sessions_user ON user_sessions(user_id);
                """
            )

    # --- Telemetry ---
    def insert_telemetry(self, item: TelemetryPayload) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO telemetry (device_id, temperature, humidity, light_lux, timestamp)
                VALUES (?, ?, ?, ?, ?)
                """,
                (item.device_id, item.temperature, item.humidity, item.light_lux, item.timestamp),
            )
            return int(cur.lastrowid)

    def get_latest_telemetry(self, device_id: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT device_id, temperature, humidity, light_lux, timestamp
                FROM telemetry
                WHERE device_id = ?
                ORDER BY id DESC LIMIT 1
                """,
                (device_id,),
            ).fetchone()
            return dict(row) if row else None

    def get_telemetry_history(self, device_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT device_id, temperature, humidity, light_lux, timestamp
                FROM telemetry
                WHERE device_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (device_id, limit),
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    # --- Device Status ---
    def upsert_device_status(self, status: DeviceStatusPayload) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO device_status (
                    device_id, fan, led, auto_mode, inference_mode, online, source, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    fan=excluded.fan,
                    led=excluded.led,
                    auto_mode=excluded.auto_mode,
                    inference_mode=excluded.inference_mode,
                    online=excluded.online,
                    source=excluded.source,
                    timestamp=excluded.timestamp
                """,
                (
                    status.device_id,
                    int(status.fan),
                    int(status.led),
                    int(status.auto_mode),
                    status.inference_mode,
                    int(status.online),
                    status.source,
                    status.timestamp,
                ),
            )

    def get_device_status(self, device_id: str) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM device_status WHERE device_id = ?",
                (device_id,),
            ).fetchone()
            if not row:
                return None
            data = dict(row)
            for key in ("fan", "led", "auto_mode", "online"):
                data[key] = bool(data[key])
            return data

    # --- Automation Rules ---
    def upsert_rules(self, rules: AutomationRules) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO automation_rules (
                    device_id, enabled, temp_high_c, temp_low_c, light_low_lux, light_high_lux, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    enabled=excluded.enabled,
                    temp_high_c=excluded.temp_high_c,
                    temp_low_c=excluded.temp_low_c,
                    light_low_lux=excluded.light_low_lux,
                    light_high_lux=excluded.light_high_lux,
                    updated_at=excluded.updated_at
                """,
                (
                    rules.device_id,
                    int(rules.enabled),
                    rules.temp_high_c,
                    rules.temp_low_c,
                    rules.light_low_lux,
                    rules.light_high_lux,
                    rules.updated_at,
                ),
            )

    def get_rules(self, device_id: str, defaults: AutomationRules) -> AutomationRules:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM automation_rules WHERE device_id = ?",
                (device_id,),
            ).fetchone()
            if not row:
                self.upsert_rules(defaults)
                return defaults
            data = dict(row)
            data["enabled"] = bool(data["enabled"])
            return AutomationRules(**data)

    # --- Command Logs ---
    def insert_command_log(
        self,
        command_id: str,
        device_id: str,
        action: str,
        target: Optional[str],
        value: Optional[bool],
        source: str,
        status: str = "pending",
        reason: str = "",
    ) -> None:
        now = utc_now_iso()
        val_int = None if value is None else int(value)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO command_logs (
                    command_id, device_id, action, target, value, source, status, reason, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (command_id, device_id, action, target, val_int, source, status, reason, now, now),
            )

    def update_command_status(self, command_id: str, status: str, reason: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE command_logs
                SET status = ?, reason = ?, updated_at = ?
                WHERE command_id = ?
                """,
                (status, reason, utc_now_iso(), command_id),
            )

    def get_command_history(self, device_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM command_logs
                WHERE device_id = ?
                ORDER BY created_at DESC LIMIT ?
                """,
                (device_id, limit),
            ).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                if d["value"] is not None:
                    d["value"] = bool(d["value"])
                result.append(d)
            return result

    # --- Voice Logs ---
    def insert_voice_log(
        self,
        device_id: str,
        transcript: str,
        language: str,
        intent: str,
        confidence: float,
        executed: bool,
        inference_mode: str,
        inference_latency_ms: float,
        response_text: str,
        raw_payload: dict[str, Any],
        timestamp: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO voice_logs (
                    device_id, transcript, language, intent, confidence,
                    executed, inference_mode, inference_latency_ms, response_text, raw_json, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    device_id,
                    transcript,
                    language,
                    intent,
                    confidence,
                    int(executed),
                    inference_mode,
                    inference_latency_ms,
                    response_text,
                    json.dumps(raw_payload, ensure_ascii=False),
                    timestamp,
                ),
            )

    def get_voice_logs(self, device_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, device_id, transcript, language, intent, confidence,
                       executed, inference_mode, inference_latency_ms, response_text, timestamp, raw_json
                FROM voice_logs
                WHERE device_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (device_id, limit),
            ).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["executed"] = bool(d["executed"])
                try:
                    d["result"] = json.loads(d.pop("raw_json"))
                except (TypeError, ValueError):
                    d["result"] = None
                result.append(d)
            return result

    # --- Benchmarks ---
    def insert_benchmark(self, item: BenchmarkRecord) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO benchmarks (
                    device_id, inference_mode, language, transcript, intent,
                    success, inference_latency_ms, e2e_latency_ms, cpu_percent,
                    memory_mb, network_bytes, notes, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.device_id,
                    item.inference_mode,
                    item.language,
                    item.transcript,
                    item.intent,
                    int(item.success),
                    item.inference_latency_ms,
                    item.e2e_latency_ms,
                    item.cpu_percent,
                    item.memory_mb,
                    item.network_bytes,
                    item.notes,
                    item.timestamp,
                ),
            )
            return int(cur.lastrowid)

    def get_benchmarks(self, device_id: Optional[str] = None, limit: int = 200) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if device_id:
                rows = conn.execute(
                    "SELECT * FROM benchmarks WHERE device_id = ? ORDER BY id DESC LIMIT ?",
                    (device_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM benchmarks ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            result = []
            for r in rows:
                d = dict(r)
                d["success"] = bool(d["success"])
                result.append(d)
            return result

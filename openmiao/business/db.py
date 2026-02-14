"""SQLite-backed business store for OpenMiao."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from openmiao.business.models import AlertRule, BusinessProfile, RevenueRecord, StaffUser


class BusinessDB:
    """Thin SQLite repository for business and revenue entities."""

    def __init__(self, db_path: Path):
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS business_profile (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    name TEXT NOT NULL DEFAULT '',
                    timezone TEXT NOT NULL DEFAULT 'America/New_York',
                    currency TEXT NOT NULL DEFAULT 'USD',
                    industry TEXT NOT NULL DEFAULT 'General',
                    owner_name TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS staff_users (
                    user_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('owner', 'staff')),
                    channel TEXT NOT NULL DEFAULT 'web',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS revenue_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    gross_revenue REAL NOT NULL,
                    net_revenue REAL NOT NULL,
                    source TEXT NOT NULL DEFAULT 'manual',
                    category TEXT NOT NULL DEFAULT 'general',
                    notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_revenue_records_date ON revenue_records(date);
                CREATE INDEX IF NOT EXISTS idx_revenue_records_source ON revenue_records(source);

                CREATE TABLE IF NOT EXISTS revenue_imports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    import_type TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    row_count INTEGER NOT NULL DEFAULT 0,
                    imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS kpi_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    window TEXT NOT NULL,
                    gross_revenue REAL NOT NULL,
                    net_revenue REAL NOT NULL,
                    mom_delta_pct REAL NOT NULL,
                    daily_run_rate REAL NOT NULL,
                    top_category TEXT NOT NULL,
                    top_source TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS alert_rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    operator TEXT NOT NULL,
                    threshold REAL NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )

    def upsert_business_profile(self, profile: BusinessProfile) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO business_profile (id, name, timezone, currency, industry, owner_name)
                VALUES (1, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    timezone=excluded.timezone,
                    currency=excluded.currency,
                    industry=excluded.industry,
                    owner_name=excluded.owner_name,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (
                    profile.name,
                    profile.timezone,
                    profile.currency,
                    profile.industry,
                    profile.owner_name,
                ),
            )

    def get_business_profile(self) -> BusinessProfile:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM business_profile WHERE id = 1").fetchone()
        if not row:
            return BusinessProfile()
        return BusinessProfile(
            name=row["name"],
            timezone=row["timezone"],
            currency=row["currency"],
            industry=row["industry"],
            owner_name=row["owner_name"],
        )

    def upsert_staff_user(self, user: StaffUser) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO staff_users (user_id, display_name, role, channel)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    display_name=excluded.display_name,
                    role=excluded.role,
                    channel=excluded.channel
                """,
                (user.user_id, user.display_name, user.role, user.channel),
            )

    def list_staff_users(self) -> list[StaffUser]:
        with self._connect() as conn:
            rows = conn.execute("SELECT user_id, display_name, role, channel FROM staff_users ORDER BY role DESC, display_name ASC").fetchall()
        return [
            StaffUser(
                user_id=row["user_id"],
                display_name=row["display_name"],
                role=row["role"],
                channel=row["channel"],
            )
            for row in rows
        ]

    def insert_revenue_records(self, records: list[RevenueRecord]) -> int:
        if not records:
            return 0
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO revenue_records (date, gross_revenue, net_revenue, source, category, notes)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        r.date,
                        r.gross_revenue,
                        r.net_revenue,
                        r.source,
                        r.category,
                        r.notes,
                    )
                    for r in records
                ],
            )
        return len(records)

    def list_revenue_records(self, start_date: str | None = None, end_date: str | None = None) -> list[RevenueRecord]:
        where = []
        params: list[str] = []
        if start_date:
            where.append("date >= ?")
            params.append(start_date)
        if end_date:
            where.append("date <= ?")
            params.append(end_date)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT date, gross_revenue, net_revenue, source, category, notes FROM revenue_records {clause} ORDER BY date ASC",
                params,
            ).fetchall()
        return [
            RevenueRecord(
                date=row["date"],
                gross_revenue=float(row["gross_revenue"]),
                net_revenue=float(row["net_revenue"]),
                source=row["source"],
                category=row["category"],
                notes=row["notes"],
            )
            for row in rows
        ]

    def record_import(self, import_type: str, source_name: str, row_count: int) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO revenue_imports (import_type, source_name, row_count) VALUES (?, ?, ?)",
                (import_type, source_name, row_count),
            )

    def save_alert_rule(self, rule: AlertRule) -> AlertRule:
        with self._connect() as conn:
            if rule.id is None:
                cur = conn.execute(
                    """
                    INSERT INTO alert_rules (name, metric, operator, threshold, enabled)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (rule.name, rule.metric, rule.operator, rule.threshold, int(rule.enabled)),
                )
                rule.id = int(cur.lastrowid)
            else:
                conn.execute(
                    """
                    UPDATE alert_rules
                    SET name=?, metric=?, operator=?, threshold=?, enabled=?
                    WHERE id=?
                    """,
                    (rule.name, rule.metric, rule.operator, rule.threshold, int(rule.enabled), rule.id),
                )
        return rule

    def list_alert_rules(self, enabled_only: bool = True) -> list[AlertRule]:
        clause = "WHERE enabled = 1" if enabled_only else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT id, name, metric, operator, threshold, enabled FROM alert_rules {clause} ORDER BY id ASC"
            ).fetchall()
        return [
            AlertRule(
                id=int(row["id"]),
                name=row["name"],
                metric=row["metric"],
                operator=row["operator"],
                threshold=float(row["threshold"]),
                enabled=bool(row["enabled"]),
            )
            for row in rows
        ]

"""
資料層：使用 SQLite 儲存名單、爬蟲原始資料、AI 判讀結果與最終分數。
選用 SQLite 是為了讓整個 Agent 可以「零額外基礎設施」就跑起來；
若名單量變大（>5萬筆）建議換成 Postgres，介面設計上維持相容。
"""
import sqlite3
import json
import os
from contextlib import contextmanager
from datetime import datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    domain TEXT UNIQUE,
    employees INTEGER,
    raw_data TEXT,           -- 爬蟲抓到的原始資料 (JSON)
    ai_analysis TEXT,        -- AI 判讀結果 (JSON)
    score_breakdown TEXT,    -- 各分類分數細節 (JSON)
    final_score REAL,
    priority TEXT,           -- high / medium / low
    status TEXT DEFAULT 'new',   -- new / analyzed / scored / notified / contacted
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS scrape_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id INTEGER,
    source TEXT,          -- job_board / news / website_scan
    fetched_at TEXT,
    success INTEGER,
    detail TEXT,
    FOREIGN KEY(company_id) REFERENCES companies(id)
);
"""


@contextmanager
def get_conn(db_path: str):
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: str):
    with get_conn(db_path) as conn:
        conn.executescript(SCHEMA)


def upsert_company(db_path: str, name: str, domain: str, employees: int = None,
                    raw_data: dict = None) -> int:
    now = datetime.utcnow().isoformat()
    with get_conn(db_path) as conn:
        cur = conn.execute("SELECT id, raw_data FROM companies WHERE domain = ?", (domain,))
        row = cur.fetchone()
        if row:
            merged = json.loads(row["raw_data"]) if row["raw_data"] else {}
            if raw_data:
                merged.update(raw_data)
            conn.execute(
                "UPDATE companies SET name=?, employees=COALESCE(?, employees), "
                "raw_data=?, updated_at=? WHERE id=?",
                (name, employees, json.dumps(merged, ensure_ascii=False), now, row["id"]),
            )
            return row["id"]
        else:
            cur = conn.execute(
                "INSERT INTO companies (name, domain, employees, raw_data, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 'new', ?, ?)",
                (name, domain, employees, json.dumps(raw_data or {}, ensure_ascii=False), now, now),
            )
            return cur.lastrowid


def save_ai_analysis(db_path: str, company_id: int, analysis: dict):
    now = datetime.utcnow().isoformat()
    with get_conn(db_path) as conn:
        conn.execute(
            "UPDATE companies SET ai_analysis=?, status='analyzed', updated_at=? WHERE id=?",
            (json.dumps(analysis, ensure_ascii=False), now, company_id),
        )


def save_score(db_path: str, company_id: int, breakdown: dict, final_score: float, priority: str):
    now = datetime.utcnow().isoformat()
    with get_conn(db_path) as conn:
        conn.execute(
            "UPDATE companies SET score_breakdown=?, final_score=?, priority=?, "
            "status='scored', updated_at=? WHERE id=?",
            (json.dumps(breakdown, ensure_ascii=False), final_score, priority, now, company_id),
        )


def mark_notified(db_path: str, company_id: int):
    with get_conn(db_path) as conn:
        conn.execute(
            "UPDATE companies SET status='notified', updated_at=? WHERE id=?",
            (datetime.utcnow().isoformat(), company_id),
        )


def log_scrape(db_path: str, company_id: int, source: str, success: bool, detail: str = ""):
    with get_conn(db_path) as conn:
        conn.execute(
            "INSERT INTO scrape_log (company_id, source, fetched_at, success, detail) "
            "VALUES (?, ?, ?, ?, ?)",
            (company_id, source, datetime.utcnow().isoformat(), int(success), detail),
        )


def get_company(db_path: str, company_id: int) -> dict:
    with get_conn(db_path) as conn:
        row = conn.execute("SELECT * FROM companies WHERE id=?", (company_id,)).fetchone()
        return dict(row) if row else None


def list_top_leads(db_path: str, limit: int = 20, min_score: float = 0) -> list:
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM companies WHERE final_score >= ? "
            "ORDER BY final_score DESC LIMIT ?",
            (min_score, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def list_pending(db_path: str, status: str) -> list:
    """取出特定 status 的公司清單，讓 pipeline 各階段可以接續處理。"""
    with get_conn(db_path) as conn:
        rows = conn.execute("SELECT * FROM companies WHERE status=?", (status,)).fetchall()
        return [dict(r) for r in rows]

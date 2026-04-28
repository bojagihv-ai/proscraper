"""
data_pipeline.py  —  7번: 스마트 데이터 파이프라인
────────────────────────────────────────────────────
수집된 데이터를 여러 백엔드에 저장한다.

지원 백엔드:
  - SQLite   (기본, 별도 설치 불필요)
  - PostgreSQL (pip install psycopg2-binary)
  - MongoDB   (pip install pymongo)
  - JSON/CSV  (파일 저장, 항상 사용 가능)

백엔드가 설정되지 않았으면 SQLite로 자동 폴백한다.
각 백엔드는 동일한 PipelineBackend 인터페이스를 구현한다.

환경변수:
  PIPELINE_BACKEND = sqlite | postgresql | mongodb | file
  DB_URL           = postgresql://user:pass@host/db
  MONGO_URL        = mongodb://localhost:27017
  MONGO_DB         = proscraper
"""

import csv
import json
import logging
import os
import sqlite3
import threading
from abc import ABC, abstractmethod
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

BACKEND_TYPE = os.getenv("PIPELINE_BACKEND", "sqlite")
OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", "output"))
OUTPUT_DIR.mkdir(exist_ok=True)


# ─── 인터페이스 ─────────────────────────────────────────

class PipelineBackend(ABC):
    """모든 백엔드가 구현해야 하는 인터페이스."""

    @abstractmethod
    def save(self, record: dict) -> None:
        """단일 레코드 저장."""

    @abstractmethod
    def save_many(self, records: list[dict]) -> int:
        """배치 저장. 반환값: 저장된 수."""

    @abstractmethod
    def query(self, filters: dict = None, limit: int = 100) -> list[dict]:
        """필터 조건으로 조회."""

    @abstractmethod
    def count(self) -> int:
        """전체 레코드 수."""

    def close(self) -> None:
        pass


# ─── SQLite 백엔드 (기본) ────────────────────────────────

class SQLiteBackend(PipelineBackend):
    """
    SQLite 기반 로컬 저장소.
    별도 서버 없이 단일 파일로 동작한다.
    """

    def __init__(self, db_path: Path = Path("crawl_results.db")) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._init()

    def _init(self) -> None:
        with self._conn() as c:
            c.execute("""
                CREATE TABLE IF NOT EXISTS results (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    url         TEXT NOT NULL,
                    status      TEXT,
                    http_code   INTEGER,
                    title       TEXT,
                    data        TEXT,   -- JSON
                    crawled_at  TEXT,
                    source_domain TEXT,
                    UNIQUE(url)
                )
            """)
            c.execute("CREATE INDEX IF NOT EXISTS idx_domain ON results(source_domain)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_status ON results(status)")

    def save(self, record: dict) -> None:
        self.save_many([record])

    def save_many(self, records: list[dict]) -> int:
        rows = [self._to_row(r) for r in records]
        with self._lock, self._conn() as c:
            c.executemany(
                "INSERT OR REPLACE INTO results "
                "(url, status, http_code, title, data, crawled_at, source_domain) "
                "VALUES (?,?,?,?,?,?,?)",
                rows,
            )
        return len(rows)

    def query(self, filters: dict = None, limit: int = 100) -> list[dict]:
        where, params = self._build_where(filters or {})
        with self._conn() as c:
            rows = c.execute(
                f"SELECT * FROM results {where} ORDER BY id DESC LIMIT ?",
                params + [limit],
            ).fetchall()
        return [dict(r) for r in rows]

    def count(self) -> int:
        with self._conn() as c:
            return c.execute("SELECT COUNT(*) FROM results").fetchone()[0]

    def export_json(self, path: Optional[Path] = None) -> Path:
        path = path or OUTPUT_DIR / f"export_{_ts()}.json"
        records = self.query(limit=100_000)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=2)
        logger.info("JSON 내보내기: %s (%d건)", path, len(records))
        return path

    def export_csv(self, path: Optional[Path] = None) -> Path:
        path = path or OUTPUT_DIR / f"export_{_ts()}.csv"
        records = self.query(limit=100_000)
        if not records:
            return path
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=records[0].keys())
            writer.writeheader()
            writer.writerows(records)
        logger.info("CSV 내보내기: %s (%d건)", path, len(records))
        return path

    # ─── 내부 유틸 ──────────────────────────────────────

    @staticmethod
    def _to_row(r: dict) -> tuple:
        from urllib.parse import urlparse
        domain = urlparse(r.get("url", "")).netloc
        return (
            r.get("url", ""),
            r.get("status", ""),
            r.get("http_code", 0),
            r.get("title", ""),
            json.dumps(r.get("data", {}), ensure_ascii=False),
            datetime.now().isoformat(),
            domain,
        )

    @staticmethod
    def _build_where(filters: dict) -> tuple:
        clauses, params = [], []
        if "status" in filters:
            clauses.append("status = ?")
            params.append(filters["status"])
        if "domain" in filters:
            clauses.append("source_domain LIKE ?")
            params.append(f"%{filters['domain']}%")
        if "title_like" in filters:
            clauses.append("title LIKE ?")
            params.append(f"%{filters['title_like']}%")
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        return where, params

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


# ─── PostgreSQL 백엔드 ───────────────────────────────────

class PostgreSQLBackend(PipelineBackend):
    """
    PostgreSQL 저장소.
    대용량·다중 워커 환경에서 SQLite보다 안정적이다.
    pip install psycopg2-binary
    """

    def __init__(self, db_url: str) -> None:
        try:
            import psycopg2  # type: ignore
            import psycopg2.extras
            self._psycopg2 = psycopg2
            self._db_url = db_url
            self._init()
        except ImportError:
            raise RuntimeError("pip install psycopg2-binary")

    def _init(self) -> None:
        with self._conn() as c:
            c.execute("""
                CREATE TABLE IF NOT EXISTS results (
                    id          SERIAL PRIMARY KEY,
                    url         TEXT UNIQUE NOT NULL,
                    status      TEXT,
                    http_code   INTEGER,
                    title       TEXT,
                    data        JSONB,
                    crawled_at  TIMESTAMPTZ DEFAULT NOW(),
                    source_domain TEXT
                )
            """)

    def save(self, record: dict) -> None:
        self.save_many([record])

    def save_many(self, records: list[dict]) -> int:
        from urllib.parse import urlparse
        with self._conn() as c:
            for r in records:
                domain = urlparse(r.get("url", "")).netloc
                c.execute(
                    "INSERT INTO results(url,status,http_code,title,data,source_domain) "
                    "VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(url) DO UPDATE "
                    "SET status=EXCLUDED.status, title=EXCLUDED.title",
                    (r.get("url"), r.get("status"), r.get("http_code"),
                     r.get("title"), json.dumps(r.get("data", {})), domain)
                )
        return len(records)

    def query(self, filters: dict = None, limit: int = 100) -> list[dict]:
        with self._conn() as c:
            c.execute("SELECT * FROM results ORDER BY id DESC LIMIT %s", (limit,))
            cols = [d[0] for d in c.description]
            return [dict(zip(cols, row)) for row in c.fetchall()]

    def count(self) -> int:
        with self._conn() as c:
            c.execute("SELECT COUNT(*) FROM results")
            return c.fetchone()[0]

    @contextmanager
    def _conn(self):
        conn = self._psycopg2.connect(self._db_url)
        cur = conn.cursor()
        try:
            yield cur
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            cur.close()
            conn.close()


# ─── MongoDB 백엔드 ──────────────────────────────────────

class MongoDBBackend(PipelineBackend):
    """
    MongoDB 저장소.
    스키마리스(schema-less)로 유연한 데이터 구조에 적합하다.
    pip install pymongo
    """

    def __init__(
        self,
        mongo_url: str = "mongodb://localhost:27017",
        db_name: str = "proscraper",
    ) -> None:
        try:
            import pymongo  # type: ignore
            client = pymongo.MongoClient(mongo_url, serverSelectionTimeoutMS=3000)
            client.server_info()  # 연결 확인
            self._col = client[db_name]["results"]
            self._col.create_index("url", unique=True)
            logger.info("MongoDB 연결 성공: %s/%s", mongo_url, db_name)
        except ImportError:
            raise RuntimeError("pip install pymongo")
        except Exception as e:
            raise RuntimeError(f"MongoDB 연결 실패: {e}")

    def save(self, record: dict) -> None:
        self.save_many([record])

    def save_many(self, records: list[dict]) -> int:
        from pymongo import ReplaceOne  # type: ignore
        ops = [
            ReplaceOne({"url": r.get("url")},
                       {**r, "crawled_at": datetime.now().isoformat()},
                       upsert=True)
            for r in records
        ]
        result = self._col.bulk_write(ops)
        return result.upserted_count + result.modified_count

    def query(self, filters: dict = None, limit: int = 100) -> list[dict]:
        cursor = self._col.find(filters or {}, {"_id": 0}).limit(limit)
        return list(cursor)

    def count(self) -> int:
        return self._col.count_documents({})


# ─── 파이프라인 팩토리 ───────────────────────────────────

class DataPipeline:
    """
    설정에 따라 적절한 백엔드를 선택하는 파사드(Facade).
    여러 백엔드에 동시에 저장하는 멀티 싱크(multi-sink) 기능도 제공한다.
    """

    def __init__(self, backends: Optional[list[PipelineBackend]] = None) -> None:
        if backends:
            self._backends = backends
        else:
            self._backends = [self._auto_backend()]

    def save(self, record: dict) -> None:
        for b in self._backends:
            try:
                b.save(record)
            except Exception as e:
                logger.error("[%s] 저장 실패: %s", type(b).__name__, e)

    def save_many(self, records: list[dict]) -> int:
        saved = 0
        for b in self._backends:
            try:
                saved = b.save_many(records)
            except Exception as e:
                logger.error("[%s] 배치 저장 실패: %s", type(b).__name__, e)
        return saved

    def query(self, filters: dict = None, limit: int = 100) -> list[dict]:
        return self._backends[0].query(filters, limit)

    def count(self) -> int:
        return self._backends[0].count()

    def export(self, fmt: str = "json") -> Path:
        """SQLite 백엔드에서 파일로 내보낸다."""
        sqlite = next((b for b in self._backends if isinstance(b, SQLiteBackend)), None)
        if sqlite:
            return sqlite.export_json() if fmt == "json" else sqlite.export_csv()
        raise RuntimeError("내보내기는 SQLite 백엔드에서만 지원됩니다.")

    # ─── 자동 백엔드 선택 ────────────────────────────────

    @staticmethod
    def _auto_backend() -> PipelineBackend:
        backend_type = BACKEND_TYPE.lower()

        if backend_type == "postgresql":
            db_url = os.getenv("DB_URL", "")
            if db_url:
                try:
                    return PostgreSQLBackend(db_url)
                except Exception as e:
                    logger.warning("PostgreSQL 연결 실패(%s) → SQLite 사용", e)

        elif backend_type == "mongodb":
            mongo_url = os.getenv("MONGO_URL", "mongodb://localhost:27017")
            db_name   = os.getenv("MONGO_DB", "proscraper")
            try:
                return MongoDBBackend(mongo_url, db_name)
            except Exception as e:
                logger.warning("MongoDB 연결 실패(%s) → SQLite 사용", e)

        logger.info("SQLite 백엔드 사용: crawl_results.db")
        return SQLiteBackend()


# ─── 전역 싱글톤 ─────────────────────────────────────────
pipeline = DataPipeline()


# ─── 유틸 ────────────────────────────────────────────────

def _ts() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")

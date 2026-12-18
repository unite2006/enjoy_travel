# 担当：兒島（SQLiteデータベースのテーブル定義，保存，取得処理あたり）

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
import sqlite3
from typing import Any, Dict, Iterator, List, Optional

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "enjoy_travel.db"
ROOM_ID_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_connection(db_path: Optional[Path] = None) -> Iterator[sqlite3.Connection]:
    target_path = Path(db_path) if db_path is not None else DEFAULT_DB_PATH
    conn = sqlite3.connect(str(target_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Optional[Path] = None) -> None:
    with get_connection(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS rooms (
                room_id TEXT PRIMARY KEY,
                room_name TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS answers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                nickname TEXT NOT NULL DEFAULT '',
                answers_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(room_id, user_id),
                FOREIGN KEY (room_id) REFERENCES rooms(room_id) ON DELETE CASCADE
            )
            """
        )
        conn.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_answers_room_id
            ON answers(room_id)
            """
        )
        conn.commit()


def generate_room_id(length: int = 8) -> str:
    return "".join(secrets.choice(ROOM_ID_ALPHABET) for _ in range(length))


def generate_user_id() -> str:
    return secrets.token_hex(12)


def create_room(room_name: str = "", db_path: Optional[Path] = None) -> Dict[str, Any]:
    cleaned_name = room_name.strip()
    now = _utc_now_iso()
    with get_connection(db_path) as conn:
        for _ in range(10):
            room_id = generate_room_id()
            try:
                conn.execute(
                    """
                    INSERT INTO rooms (room_id, room_name, created_at)
                    VALUES (?, ?, ?)
                    """,
                    (room_id, cleaned_name, now),
                )
                conn.commit()
                return {
                    "room_id": room_id,
                    "room_name": cleaned_name,
                    "created_at": now,
                }
            except sqlite3.IntegrityError:
                continue
    raise RuntimeError("ルームIDの生成に失敗しました")


def get_room(room_id: str, db_path: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT room_id, room_name, created_at
            FROM rooms
            WHERE room_id = ?
            """,
            (room_id,),
        ).fetchone()
    if row is None:
        return None
    return dict(row)


def room_exists(room_id: str, db_path: Optional[Path] = None) -> bool:
    return get_room(room_id, db_path=db_path) is not None


def _row_to_answer_dict(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        parsed_answers = json.loads(row["answers_json"])
    except json.JSONDecodeError:
        parsed_answers = {}
    return {
        "id": row["id"],
        "room_id": row["room_id"],
        "user_id": row["user_id"],
        "nickname": row["nickname"],
        "answers": parsed_answers,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def save_answer(
    room_id: str,
    answers_data: Dict[str, Any],
    user_id: Optional[str] = None,
    nickname: str = "",
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    # 同一ルーム内で同じユーザーIDが再送信された場合は上書き更新する．
    resolved_user_id = user_id.strip() if user_id and user_id.strip() else generate_user_id()
    cleaned_nickname = nickname.strip()
    now = _utc_now_iso()
    serialized = json.dumps(answers_data, ensure_ascii=False)

    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO answers (room_id, user_id, nickname, answers_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(room_id, user_id) DO UPDATE SET
                nickname = excluded.nickname,
                answers_json = excluded.answers_json,
                updated_at = excluded.updated_at
            """,
            (room_id, resolved_user_id, cleaned_nickname, serialized, now, now),
        )
        conn.commit()
        row = conn.execute(
            """
            SELECT id, room_id, user_id, nickname, answers_json, created_at, updated_at
            FROM answers
            WHERE room_id = ? AND user_id = ?
            """,
            (room_id, resolved_user_id),
        ).fetchone()
    return _row_to_answer_dict(row)


def get_answers_by_room(room_id: str, db_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT id, room_id, user_id, nickname, answers_json, created_at, updated_at
            FROM answers
            WHERE room_id = ?
            ORDER BY created_at ASC, id ASC
            """,
            (room_id,),
        ).fetchall()
    return [_row_to_answer_dict(row) for row in rows]


def get_answer_by_user(
    room_id: str,
    user_id: str,
    db_path: Optional[Path] = None,
) -> Optional[Dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT id, room_id, user_id, nickname, answers_json, created_at, updated_at
            FROM answers
            WHERE room_id = ? AND user_id = ?
            """,
            (room_id, user_id),
        ).fetchone()
    if row is None:
        return None
    return _row_to_answer_dict(row)


def delete_answer(room_id: str, user_id: str, db_path: Optional[Path] = None) -> bool:
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            DELETE FROM answers
            WHERE room_id = ? AND user_id = ?
            """,
            (room_id, user_id),
        )
        conn.commit()
    return cursor.rowcount > 0

"""Persistent single-shot fan schedules. Only the monitor loop dispatches them."""

import math
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")
MAX_AHEAD_SECONDS = 30 * 24 * 60 * 60
GRACE_SECONDS = 60
MAX_PENDING = 20


def iso_time(timestamp):
    return datetime.fromtimestamp(timestamp, TAIPEI).isoformat(timespec="seconds")


def parse_run_at(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("預約時間必須是含時區的 ISO 日期時間")
    try:
        date = datetime.fromisoformat(value)
        if date.tzinfo is None or date.utcoffset() is None:
            raise ValueError
        stamp = date.timestamp()
        if not math.isfinite(stamp):
            raise ValueError
        return stamp
    except (ValueError, OverflowError, OSError):
        raise ValueError("預約時間必須是含時區的 ISO 日期時間") from None


class Scheduler:
    """SQLite persists pending jobs; a claimed job is never replayed after crash."""

    def __init__(self, path=":memory:"):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._db:
            self._db.execute("""
                CREATE TABLE IF NOT EXISTS schedules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    device TEXT NOT NULL,
                    action TEXT NOT NULL,
                    minutes INTEGER NOT NULL,
                    run_at REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending'
                )
            """)
            self._db.execute(
                "UPDATE schedules SET status='unknown' WHERE status='dispatching'"
            )

    @staticmethod
    def _row(row):
        result = dict(row)
        result["run_at"] = iso_time(result["run_at"])
        return result

    def create(self, device, action, minutes, run_at, *, now=None):
        now = time.time() if now is None else now
        if device != "fan":
            raise ValueError("此設備尚未支援控制")
        if action not in ("on", "off", "auto"):
            raise ValueError("不支援的操作")
        if type(minutes) is not int or not 1 <= minutes <= 30:
            raise ValueError("控制時間必須介於 1 至 30 分鐘")
        stamp = parse_run_at(run_at)
        if not now < stamp <= now + MAX_AHEAD_SECONDS:
            raise ValueError("預約時間必須在未來 30 天內")
        with self._lock, self._db:
            count = self._db.execute(
                "SELECT COUNT(*) FROM schedules WHERE status='pending'"
            ).fetchone()[0]
            if count >= MAX_PENDING:
                raise ValueError("最多可同時保留 20 筆預約")
            # Prevent accidental duplicate commands with identical parameters/time.
            if self._db.execute(
                """SELECT 1 FROM schedules WHERE status='pending'
                   AND device=? AND action=? AND minutes=? AND run_at=?""",
                (device, action, minutes, stamp),
            ).fetchone():
                raise ValueError("已有相同時間及內容的預約")
            cur = self._db.execute(
                "INSERT INTO schedules(device,action,minutes,run_at) VALUES (?,?,?,?)",
                (device, action, minutes, stamp),
            )
            row = self._db.execute(
                "SELECT * FROM schedules WHERE id=?", (cur.lastrowid,)
            ).fetchone()
            return self._row(row)

    def _expire(self, now):
        self._db.execute(
            "UPDATE schedules SET status='expired' WHERE status='pending' AND run_at<=?",
            (now - GRACE_SECONDS,),
        )

    def snapshot(self, *, now=None):
        now = time.time() if now is None else now
        with self._lock, self._db:
            self._expire(now)
            rows = self._db.execute(
                "SELECT * FROM schedules WHERE status='pending' ORDER BY run_at,id"
            ).fetchall()
            recent = self._db.execute(
                """SELECT * FROM schedules WHERE status!='pending'
                   ORDER BY id DESC LIMIT 10"""
            ).fetchall()
            return {
                "pending": [self._row(row) for row in rows],
                "recent": [self._row(row) for row in recent],
            }

    def cancel(self, schedule_id, *, now=None):
        now = time.time() if now is None else now
        if type(schedule_id) is not int or not 1 <= schedule_id <= 2**63 - 1:
            raise ValueError("無效的預約 ID")
        with self._lock, self._db:
            self._expire(now)
            cur = self._db.execute(
                "UPDATE schedules SET status='cancelled' WHERE id=? AND status='pending'",
                (schedule_id,),
            )
            if cur.rowcount != 1:
                raise ValueError("找不到尚未送出的預約")
            return self._row(self._db.execute(
                "SELECT * FROM schedules WHERE id=?", (schedule_id,)
            ).fetchone())

    def dispatch(self, control, co2, *, now=None):
        """Submit at most one due job per valid sample; never directly touch GPIO."""
        now = time.time() if now is None else now
        with self._lock:
            with self._db:
                self._expire(now)
                row = self._db.execute(
                    """SELECT * FROM schedules WHERE status='pending' AND run_at<=?
                       ORDER BY run_at,id LIMIT 1""",
                    (now,),
                ).fetchone()
            if row is None or control.snapshot()["pending"]:
                return None
            # A current valid sample is necessary for manual on/off.
            # Auto can restore the policy without a sample.
            if row["action"] != "auto" and (
                co2 is None or not math.isfinite(co2) or co2 <= 0
            ):
                return None

            # Persist the claim before enqueueing. On restart, uncertain jobs
            # are not executed twice. This errs toward missed, not repeated, work.
            with self._db:
                cur = self._db.execute(
                    "UPDATE schedules SET status='dispatching' WHERE id=? AND status='pending'",
                    (row["id"],),
                )
                if cur.rowcount != 1:
                    return None
            try:
                control.submit(row["device"], row["action"], row["minutes"])
            except ValueError as exc:
                # A direct command may win the single-slot queue concurrently.
                if control.snapshot()["pending"]:
                    new_status = "pending"
                else:
                    new_status = "failed"
                    print(f"[SCHEDULE] #{row['id']} 無法送出：{exc}")
                with self._db:
                    self._db.execute(
                        "UPDATE schedules SET status=? WHERE id=?",
                        (new_status, row["id"]),
                    )
                return None

            with self._db:
                self._db.execute(
                    "UPDATE schedules SET status='submitted' WHERE id=?", (row["id"],)
                )
            print(f"[SCHEDULE] #{row['id']} 已送交控制服務")
            return row["id"]

    def close(self):
        with self._lock:
            self._db.close()

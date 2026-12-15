"""Long-lived accounts and review material. No resume, raw JD, audio or live state."""
from __future__ import annotations

from datetime import datetime
from functools import lru_cache
from hashlib import sha256, scrypt
import json
from pathlib import Path
import secrets
import sqlite3
from threading import BoundedSemaphore, Lock
import time
from uuid import uuid4

from app.agent.evidence import review_records
from app.core.config import settings
from app.services.training import build_plan, LOCAL, topics, skill_history
from app.models.interview import AnswerRecord, InterviewContext
from app.services.interview_flow import SessionError

LOGIN_SECONDS = 14 * 86400
_hash_slots = BoundedSemaphore(2)


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def password_key(password: str, salt: bytes) -> bytes:
    with _hash_slots:
        return scrypt(password.encode(), salt=salt, n=32768, r=8, p=3, maxmem=64 << 20, dklen=32)


def topic_key(record: dict, role: str) -> str:
    # An original question can recur across many interviews. Personal follow-ups
    # must never inherit the identity of a bank question that inspired them.
    if record["bank_id"]:
        return record["bank_id"]
    source = json.dumps([role, record["phase"], record["question_text"]], ensure_ascii=False)
    return "retry:" + digest(source)


def report_data(ctx: InterviewContext) -> tuple[dict, dict]:
    detail = ctx.model_dump(mode="json", include={
        "session_id", "target_position", "focus_question_id", "elapsed_seconds",
        "difficulty", "scorecard", "interviewer_style", "duration_minutes",
    })
    card = detail["scorecard"]
    answers = detail["answer_records"] = review_records(ctx)
    for record in answers:
        record["practice_id"] = topic_key(record, card["role"])
    detail["completed_at"] = ctx.completed_at.astimezone().isoformat()
    summary = {k: detail[k] for k in (
        "session_id", "target_position", "focus_question_id", "elapsed_seconds", "difficulty", "completed_at",
    )}
    summary.update(
        role=card["role"], answers=len(answers), score=card["overall_score"],
        title=answers[0]["question_text"] if ctx.focus_question_id else ctx.target_position or card["role"],
        is_estimate=card["is_estimate"], rules_version=card["rules_version"],
        model=card["model"], prompt_version=card["prompt_version"], duration_minutes=ctx.duration_minutes,
        dimensions={row["dimension"]: row["score"] for row in card["dimension_scores"]},
    )
    return summary, detail


def note(detail: dict, item: dict, state: str, reason: str) -> dict:
    return dict(session_id=detail["session_id"], question_id=item["question_id"],
                practice_id=item["practice_id"], title=item["question_text"],
                role=detail["scorecard"]["role"], score=item["draft_score"],
                completed_at=detail["completed_at"], is_estimate=item["is_estimate"],
                state=state, reason=reason)


def encode(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class LearningStore:
    def __init__(self, path: str):
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path or ":memory:", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = Lock()
        self.db.executescript("""
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS learners (
                id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, display_name TEXT NOT NULL,
                target_role TEXT NOT NULL DEFAULT '', salt BLOB NOT NULL, password_hash BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS logins (
                token_hash TEXT PRIMARY KEY, learner TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE,
                expires REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reports (
                sid TEXT PRIMARY KEY, learner TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE,
                completed REAL NOT NULL, summary TEXT NOT NULL, detail TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS by_learner ON reports(learner, completed DESC);
            CREATE TABLE IF NOT EXISTS attempts (
                learner TEXT NOT NULL, practice_id TEXT NOT NULL, completed REAL NOT NULL,
                sid TEXT NOT NULL REFERENCES reports(sid) ON DELETE CASCADE, idx INTEGER NOT NULL,
                PRIMARY KEY (sid,idx)
            );
            CREATE INDEX IF NOT EXISTS previous_attempt ON attempts(learner,practice_id,completed DESC);
            CREATE INDEX IF NOT EXISTS recent_attempt ON attempts(learner, completed DESC);
            CREATE TABLE IF NOT EXISTS notebook (
                learner TEXT NOT NULL REFERENCES learners(id) ON DELETE CASCADE, practice_id TEXT NOT NULL,
                sid TEXT NOT NULL REFERENCES reports(sid) ON DELETE CASCADE, updated REAL NOT NULL,
                data TEXT NOT NULL, PRIMARY KEY(learner, practice_id)
            );
            CREATE TABLE IF NOT EXISTS removed_reports (sid TEXT PRIMARY KEY, expires REAL NOT NULL);
        """)

    def authenticate(self, username: str, password: str, register: bool, previous: str) -> tuple[dict, str]:
        name = username.lower()
        with self.lock:
            row = self.db.execute("SELECT * FROM learners WHERE username=?", (name,)).fetchone()
        salt = secrets.token_bytes(16) if register or not row else row["salt"]
        key = password_key(password, salt)
        token = secrets.token_urlsafe(32)
        with self.lock, self.db:
            if register:
                uid = uuid4().hex
                try:
                    self.db.execute(
                        "INSERT INTO learners (id,username,display_name,salt,password_hash) VALUES(?,?,?,?,?)",
                        (uid, name, username, salt, key),
                    )
                except sqlite3.IntegrityError:
                    raise SessionError("此用户名已被注册，请直接登录或换一个用户名") from None
            else:
                if not row or not secrets.compare_digest(key, row["password_hash"]):
                    raise SessionError("用户名或密码不正确", 401)
                uid = row["id"]
            self.db.execute("DELETE FROM logins WHERE expires<=? OR token_hash=?", (time.time(), digest(previous)))
            self.db.execute("INSERT INTO logins VALUES(?,?,?)", (digest(token), uid, time.time()+LOGIN_SECONDS))
            return self._profile(uid), token

    def logout(self, token: str):
        with self.lock, self.db:
            self.db.execute("DELETE FROM logins WHERE token_hash=?", (digest(token),))

    def identify(self, token: str) -> str:
        with self.lock:
            row = self.db.execute("SELECT learner FROM logins WHERE token_hash=? AND expires>?",
                                  (digest(token), time.time())).fetchone()
            return row[0] if row else ""

    def _profile(self, uid: str) -> dict:
        return dict(self.db.execute(
            "SELECT id, username, display_name, target_role FROM learners WHERE id=?", (uid,)
        ).fetchone())

    def profile(self, uid: str) -> dict:
        with self.lock:
            return self._profile(uid)

    def edit(self, uid: str, display_name: str, target_role: str) -> dict:
        with self.lock, self.db:
            self.db.execute("UPDATE learners SET display_name=?, target_role=? WHERE id=?",
                            (display_name, target_role, uid))
            return self._profile(uid)

    def _put_note(self, uid: str, entry: dict):
        self.db.execute("""INSERT INTO notebook VALUES(?,?,?,?,?)
                        ON CONFLICT(learner,practice_id) DO UPDATE SET
                        sid=excluded.sid, updated=excluded.updated, data=excluded.data""",
                        (uid, entry["practice_id"], entry["session_id"], time.time(), encode(entry)))

    def archive(self, ctx: InterviewContext) -> str:
        if not ctx.learner_id or not ctx.scorecard or not ctx.completed_at or not ctx.answer_records:
            return "guest"
        summary, detail = report_data(ctx)
        uid, sid = ctx.learner_id, ctx.session_id
        with self.lock, self.db:
            # A retried /finish must not re-open mastered questions or revive a deleted report.
            self.db.execute("DELETE FROM removed_reports WHERE expires<=?", (time.time(),))
            if self.db.execute("SELECT 1 FROM removed_reports WHERE sid=?", (sid,)).fetchone():
                return "removed"
            inserted = self.db.execute(
                "INSERT INTO reports VALUES(?,?,?,?,?) ON CONFLICT(sid) DO NOTHING",
                (sid, uid, ctx.completed_at.timestamp(), encode(summary), encode(detail)),
            ).rowcount
            if inserted:
                for idx, item in enumerate(detail["answer_records"]):
                    self.db.execute("INSERT INTO attempts VALUES(?,?,?,?,?)",
                                    (uid, item["practice_id"], ctx.completed_at.timestamp(), sid, idx))
                    if not item["is_estimate"] and item["draft_score"] in (1, 2):
                        self._put_note(uid, note(detail, item, "pending", "low_score"))
        return "saved"

    def overview(self, uid: str) -> dict:
        with self.lock:
            summaries = self.db.execute("SELECT summary FROM reports WHERE learner=? ORDER BY completed DESC, rowid DESC",
                                        (uid,)).fetchall()
            entries = self.db.execute("SELECT data FROM notebook WHERE learner=? ORDER BY updated DESC",
                                      (uid,)).fetchall()
        return {"history": [json.loads(r[0]) for r in summaries], "mistakes": [json.loads(r[0]) for r in entries]}

    def recent_bank_ids(self, uid: str) -> list[str]:
        with self.lock:
            rows = self.db.execute("""
                SELECT practice_id FROM attempts
                WHERE learner=? AND practice_id NOT LIKE 'retry:%'
                ORDER BY completed DESC, rowid DESC LIMIT 50""", (uid,)).fetchall()
        return [row[0] for row in rows]

    def _events(self, uid: str):
        return [dict(r) for r in self.db.execute("""
                SELECT a.practice_id, a.completed, json_extract(r.summary, '$.role') AS role,
                       json_extract(r.detail,'$.answer_records['||a.idx||'].draft_score') AS score,
                       json_extract(r.detail,'$.answer_records['||a.idx||'].is_estimate') AS estimate
                FROM attempts a JOIN reports r ON a.sid=r.sid
                WHERE a.learner=? AND r.learner=? ORDER BY a.completed,a.rowid
            """, (uid, uid)).fetchall()]

    def skills(self, uid: str, role: str):
        with self.lock:
            events = self._events(uid)
        return skill_history(events, role)

    def training(self, uid: str) -> dict:
        with self.lock:
            role = self._profile(uid)["target_role"]
            events = self._events(uid)
            notes = self.db.execute("SELECT data FROM notebook WHERE learner=? ORDER BY updated DESC",
                                    (uid,)).fetchall()
        return build_plan(uid, role, events, [json.loads(r[0]) for r in notes],
                          datetime.now(LOCAL).date())

    def _detail(self, uid: str, sid: str) -> dict:
        row = self.db.execute("SELECT detail FROM reports WHERE sid=? AND learner=?", (sid, uid)).fetchone()
        if not row:
            raise SessionError("未找到该练习记录", 404)
        return json.loads(row[0])

    def report(self, uid: str, sid: str) -> dict:
        with self.lock:
            detail = self._detail(uid, sid)
            # Only join older attempts at read time. No copies of an old answer
            # persist in later reports after the source is deleted.
            for item in detail["answer_records"]:
                topic = topics().get(item["practice_id"])
                if topic:
                    item["topic"] = topic.topic
                match = self.db.execute("""
                    SELECT r.detail, a.idx FROM attempts a JOIN reports r ON r.sid=a.sid
                    JOIN reports current ON current.sid=? AND current.learner=r.learner
                    WHERE a.learner=? AND r.learner=? AND a.practice_id=?
                    AND a.completed < current.completed
                    ORDER BY a.completed DESC LIMIT 1""", (sid, uid, uid, item["practice_id"])).fetchone()
                if not match:
                    continue
                previous = json.loads(match["detail"])
                old = previous["answer_records"][match["idx"]]
                if old["question_text"] != item["question_text"]:
                    continue
                comparable = (
                    not item["is_estimate"] and not old["is_estimate"]
                    and old["review"] and item["review"] and old["review"] == item["review"]
                    and old["model"] == item["model"] and old["prompt_version"] == item["prompt_version"]
                    and previous["scorecard"]["rules_version"] == detail["scorecard"]["rules_version"]
                    and previous.get("duration_minutes") == detail.get("duration_minutes")
                    and previous["difficulty"] == detail["difficulty"]
                    and bool(previous["focus_question_id"]) == bool(detail["focus_question_id"])
                    and old["draft_score"] is not None and item["draft_score"] is not None
                )
                item["previous"] = {
                    "completed_at": previous["completed_at"], "answer": old["candidate_answer"],
                    "gap": old["gap"], "score": old["draft_score"] if comparable else None,
                    "new_evidence": [q for q in item["evidence"] if q and q in item["candidate_answer"]
                                     and q not in old["candidate_answer"]],
                }
            return detail

    def remove(self, uid: str, sid: str):
        with self.lock, self.db:
            if not self.db.execute("DELETE FROM reports WHERE sid=? AND learner=?", (sid, uid)).rowcount:
                raise SessionError("未找到该练习记录", 404)
            self.db.execute("INSERT INTO removed_reports VALUES(?,?)", (sid, time.time()+86400))

    def mark(self, uid: str, sid: str, qid: str, state: str):
        with self.lock, self.db:
            detail = self._detail(uid, sid)
            item = next((r for r in detail["answer_records"] if r["question_id"] == qid
                         or any(c["question_id"] == qid for c in r.get("follow_ups", []))), None)
            if not item:
                raise SessionError("未找到此题", 404)
            args = (uid, item["practice_id"])
            if state == "remove":
                self.db.execute("DELETE FROM notebook WHERE learner=? AND practice_id=?", args)
                return
            row = self.db.execute("SELECT data FROM notebook WHERE learner=? AND practice_id=?", args).fetchone()
            entry = json.loads(row[0]) if row else note(detail, item, state, "manual")
            if entry["state"] == "mastered" and state == "pending":
                entry["reopened"] = time.time()
            entry["state"] = state
            self._put_note(uid, entry)

    def replay(self, uid: str, key: str) -> tuple[str, AnswerRecord]:
        with self.lock:
            row = self.db.execute("""
                SELECT r.detail, a.idx FROM attempts a JOIN reports r ON r.sid=a.sid
                WHERE a.learner=? AND r.learner=? AND a.practice_id=?
                ORDER BY a.completed DESC LIMIT 1""", (uid, uid, key)).fetchone()
            if not row:
                raise SessionError("该题已移除，请刷新记录后重新选择", 404)
            detail = json.loads(row["detail"])
            record = detail["answer_records"][row["idx"]]
            return detail["scorecard"]["role"], AnswerRecord.model_validate(record)


@lru_cache(maxsize=1)
def learning_store() -> LearningStore:
    return LearningStore(settings.learning_db_path)

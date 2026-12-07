"""Accounts, sessions and job ownership for the web tier. The control plane stays tenant-blind."""

import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

_NAME = re.compile(r"[a-z][a-z0-9_-]{1,31}")
_DUMMY_SALT = b"\x00" * 16


@dataclass(frozen=True)
class User:
    username: str
    tenant: str


@dataclass(frozen=True)
class Session:
    user: User
    csrf: str


@dataclass(frozen=True)
class LoginLimits:
    """Failed logins allowed per window before the form refuses without checking passwords."""

    per_username: int = 5
    per_client: int = 20
    window_seconds: float = 15 * 60


_KEY_LIMIT = 64  # bound what an attacker-chosen username or address can store


class UserStore:
    def __init__(self, path: str, *, iterations: int = 600_000):
        if iterations < 1000:
            raise ValueError("too few hash iterations")
        self.path = path
        self.iterations = iterations
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.executescript(
                """CREATE TABLE IF NOT EXISTS users (
                       username TEXT PRIMARY KEY, tenant TEXT NOT NULL,
                       salt BLOB NOT NULL, hash BLOB NOT NULL, iterations INTEGER NOT NULL);
                   CREATE TABLE IF NOT EXISTS sessions (
                       token_hash TEXT PRIMARY KEY, username TEXT NOT NULL REFERENCES users,
                       csrf TEXT NOT NULL, expires REAL NOT NULL);
                   CREATE TABLE IF NOT EXISTS jobs (
                       job_id TEXT PRIMARY KEY, tenant TEXT NOT NULL,
                       username TEXT NOT NULL, created REAL NOT NULL);
                   CREATE TABLE IF NOT EXISTS ai_solo_jobs (job_id TEXT PRIMARY KEY);
                   CREATE TABLE IF NOT EXISTS batches (
                       batch_id TEXT PRIMARY KEY, tenant TEXT NOT NULL,
                       username TEXT NOT NULL, created REAL NOT NULL);
                   CREATE TABLE IF NOT EXISTS login_failures (
                       key TEXT PRIMARY KEY, count INTEGER NOT NULL,
                       window_start REAL NOT NULL);"""
            )

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def _hash(self, password: str, salt: bytes, iterations: int) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)

    def add(self, username: str, password: str, tenant: str) -> User:
        if not _NAME.fullmatch(username) or not _NAME.fullmatch(tenant):
            raise ValueError("invalid username or tenant")
        if len(password) < 12:
            raise ValueError("password must have at least 12 characters")
        salt = secrets.token_bytes(16)
        try:
            with self._db() as db:
                db.execute(
                    "INSERT INTO users VALUES (?,?,?,?,?)",
                    (
                        username,
                        tenant,
                        salt,
                        self._hash(password, salt, self.iterations),
                        self.iterations,
                    ),
                )
        except sqlite3.IntegrityError:
            raise ValueError("user exists") from None
        return User(username, tenant)

    def authenticate(self, username: str, password: str) -> User | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row is None:
            # Spend the same work for unknown users so timing does not reveal them.
            self._hash(password, _DUMMY_SALT, self.iterations)
            return None
        candidate = self._hash(password, row["salt"], row["iterations"])
        if not hmac.compare_digest(candidate, row["hash"]):
            return None
        return User(row["username"], row["tenant"])

    # Failed-login limits. Unknown usernames are counted like real ones, so the limit
    # does not reveal which accounts exist.

    @staticmethod
    def _failure_keys(username: str, client: str) -> tuple[tuple[str, str], ...]:
        return (
            ("username", f"user:{username[:_KEY_LIMIT]}"),
            ("client", f"client:{client[:_KEY_LIMIT]}"),
        )

    def login_blocked(self, username: str, client: str, now: float, limits: LoginLimits) -> bool:
        caps = {"username": limits.per_username, "client": limits.per_client}
        with self._db() as db:
            for kind, key in self._failure_keys(username, client):
                row = db.execute(
                    "SELECT count, window_start FROM login_failures WHERE key=?", (key,)
                ).fetchone()
                if (
                    row is not None
                    and now - row["window_start"] < limits.window_seconds
                    and row["count"] >= caps[kind]
                ):
                    return True
        return False

    def record_login_failure(
        self, username: str, client: str, now: float, limits: LoginLimits
    ) -> None:
        with self._db() as db:
            # Expired windows start over, and their rows are purged on every write.
            db.execute(
                "DELETE FROM login_failures WHERE window_start <= ?",
                (now - limits.window_seconds,),
            )
            for _, key in self._failure_keys(username, client):
                db.execute(
                    """INSERT INTO login_failures VALUES (?, 1, ?)
                       ON CONFLICT(key) DO UPDATE SET count = count + 1""",
                    (key, now),
                )

    def clear_login_failures(self, username: str) -> None:
        # Only the account's own count. A client count is never reset by a success, or an
        # attacker could log in to their own account to keep spraying others.
        with self._db() as db:
            db.execute("DELETE FROM login_failures WHERE key=?", (f"user:{username[:_KEY_LIMIT]}",))

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def start_session(self, user: User, ttl_seconds: float) -> str:
        token = secrets.token_urlsafe(32)
        with self._db() as db:
            db.execute(
                "INSERT INTO sessions VALUES (?,?,?,?)",
                (
                    self._token_hash(token),
                    user.username,
                    secrets.token_urlsafe(32),
                    time.time() + ttl_seconds,
                ),
            )
        return token

    def session(self, token: str | None) -> Session | None:
        if not token:
            return None
        with self._db() as db:
            row = db.execute(
                """SELECT s.csrf, s.expires, u.username, u.tenant FROM sessions s
                   JOIN users u ON u.username = s.username WHERE s.token_hash=?""",
                (self._token_hash(token),),
            ).fetchone()
            if row is None:
                return None
            if row["expires"] <= time.time():
                db.execute("DELETE FROM sessions WHERE token_hash=?", (self._token_hash(token),))
                return None
        return Session(User(row["username"], row["tenant"]), row["csrf"])

    def end_session(self, token: str | None) -> None:
        if token:
            with self._db() as db:
                db.execute("DELETE FROM sessions WHERE token_hash=?", (self._token_hash(token),))

    def record_job(self, job_id: str, user: User, *, ai_model: bool = False) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO jobs VALUES (?,?,?,?)",
                (job_id, user.tenant, user.username, time.time()),
            )
            if ai_model:
                db.execute("INSERT INTO ai_solo_jobs VALUES (?)", (job_id,))

    def ai_solo_jobs_for(self, user: User) -> list[str]:
        with self._db() as db:
            return [
                row["job_id"]
                for row in db.execute(
                    """SELECT j.job_id FROM jobs j JOIN ai_solo_jobs s USING(job_id)
                       WHERE j.tenant=? ORDER BY j.created DESC""",
                    (user.tenant,),
                )
            ]

    def owns(self, user: User, job_id: str) -> bool:
        with self._db() as db:
            row = db.execute("SELECT tenant FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        return row is not None and row["tenant"] == user.tenant

    def record_batch(self, batch_id: str, job_ids: list[str], user: User) -> None:
        """A Swarm and its jobs, in one transaction, so a page never sees half of it."""
        now = time.time()
        with self._db() as db:
            db.execute(
                "INSERT INTO batches VALUES (?,?,?,?)", (batch_id, user.tenant, user.username, now)
            )
            db.executemany(
                "INSERT INTO jobs VALUES (?,?,?,?)",
                [(job_id, user.tenant, user.username, now) for job_id in job_ids],
            )

    def owns_batch(self, user: User, batch_id: str) -> bool:
        with self._db() as db:
            row = db.execute("SELECT tenant FROM batches WHERE batch_id=?", (batch_id,)).fetchone()
        return row is not None and row["tenant"] == user.tenant

    def jobs_for(self, user: User) -> list[str]:
        with self._db() as db:
            rows = db.execute(
                "SELECT job_id FROM jobs WHERE tenant=? ORDER BY created DESC", (user.tenant,)
            ).fetchall()
        return [row["job_id"] for row in rows]


def main() -> None:
    import argparse
    import getpass

    parser = argparse.ArgumentParser(description="Add a web user.")
    parser.add_argument("username")
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--db", default="var/web.sqlite3")
    args = parser.parse_args()
    password = getpass.getpass("Password (12+ characters): ")
    UserStore(args.db).add(args.username, password, args.tenant)
    print(f"added {args.username} to {args.tenant}")


if __name__ == "__main__":
    main()

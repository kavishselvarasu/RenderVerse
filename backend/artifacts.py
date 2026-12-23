"""Private pilot artifact store. Only individual pilot keys enable retention."""
import asyncio
import hashlib
import logging
import os
import secrets
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from time import time

from fastapi import HTTPException
from fastapi.responses import FileResponse

ROOT = Path("artifacts")
TTL = int(os.getenv("ARTIFACT_TTL_HOURS", "24")) * 3600
CAPACITY = int(os.getenv("ARTIFACT_STORE_MB", "4096")) * 1024**2
KEYS = [key.strip() for key in os.getenv("RENDERVERSE_USER_KEYS", "").split(",") if key.strip()]
if any(len(key) < 32 or not key.isascii() for key in KEYS) or min(TTL, CAPACITY) <= 0:
    raise RuntimeError("Use distinct random ASCII pilot keys of 32+ characters and positive storage limits.")


def owner(key):
    if key and key.isascii() and any(secrets.compare_digest(key, k) for k in KEYS):
        return hashlib.sha256(key.encode()).hexdigest()
    return None


@contextmanager
def catalog():
    ROOT.mkdir(mode=0o700, exist_ok=True)
    db = sqlite3.connect(ROOT / "index.sqlite3")
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute("""CREATE TABLE IF NOT EXISTS results (
                id TEXT PRIMARY KEY, owner TEXT, filename TEXT, format TEXT,
                created REAL, expires REAL, size INTEGER)""")
            yield db
    finally:
        db.close()


def purge():
    with catalog() as db:
        for row in db.execute("SELECT id FROM results WHERE expires <= ?", (time(),)).fetchall():
            try:
                (ROOT / row["id"]).unlink(missing_ok=True)
            except PermissionError:
                continue  # Windows can hold a file open during a download.
            db.execute("DELETE FROM results WHERE id = ?", (row["id"],))


async def sweep():
    while True:
        try:
            await asyncio.to_thread(purge)
        except (OSError, sqlite3.Error):
            logging.exception("Artifact cleanup failed")
        await asyncio.sleep(300)


def save(user, filename, path):
    purge()
    identifier = secrets.token_hex(16)
    target = ROOT / identifier
    size = path.stat().st_size
    now = time()
    try:
        with catalog() as db:
            db.execute("BEGIN IMMEDIATE")
            used = db.execute("SELECT coalesce(sum(size),0) FROM results").fetchone()[0]
            if used + size > CAPACITY:
                return False
            shutil.copyfile(path, target)
            db.execute("INSERT INTO results VALUES (?,?,?,?,?,?,?)",
                       (identifier, user, filename, path.suffix[1:].upper(), now, now + TTL, size))
    except (OSError, sqlite3.Error):
        target.unlink(missing_ok=True)
        raise
    return True


def history(user):
    with catalog() as db:
        return [dict(row) for row in db.execute(
            """SELECT id, filename, format, created, expires, size FROM results
               WHERE owner = ? AND expires > ? ORDER BY created DESC LIMIT 100""", (user, time()))]


def download(user, identifier):
    with catalog() as db:
        row = db.execute("SELECT * FROM results WHERE owner = ? AND id = ? AND expires > ?",
                         (user, identifier, time())).fetchone()
    if not row or not (ROOT / row["id"]).is_file():
        raise HTTPException(404, "Result unavailable.")
    return FileResponse(ROOT / row["id"], filename=f"render_{identifier}.{row['format'].lower()}",
                        headers={"Cache-Control": "private, no-store"})

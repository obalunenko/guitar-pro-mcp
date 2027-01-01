"""Persistent history of immutable file edits. Never overwrite a user file."""
import json
import os
import sqlite3
from contextlib import closing
from collections import OrderedDict
from hashlib import sha256
from pathlib import Path
from threading import RLock
from shutil import copyfile

SNAPSHOT_LIMIT = 512 * 1024**2
_LOCK=RLock()
_LINKS=OrderedDict()


def database():
    root = Path(os.getenv("GP_MCP_HOME", "~/.local/share/guitar-pro-mcp")).expanduser()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = root / "history.sqlite3"
    path.touch(mode=0o600, exist_ok=True)
    db = sqlite3.connect(path, timeout=3)
    db.execute("CREATE TABLE IF NOT EXISTS links (target TEXT UNIQUE, payload TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS snapshots (digest BLOB UNIQUE, content BLOB NOT NULL)")
    return db


def snapshot(db, path, digest):
    if db.execute("SELECT 1 FROM snapshots WHERE digest=?", (digest,)).fetchone():
        return
    if path.stat().st_size > 128 * 1024**2:
        return
    content = path.read_bytes()
    if sha256(content).digest() != digest:
        raise ValueError("Score changed while taking snapshot")
    db.execute("INSERT OR IGNORE INTO snapshots VALUES (?,?)", (digest, content))
    total = db.execute("SELECT SUM(length(content)) FROM snapshots").fetchone()[0]
    while total > SNAPSHOT_LIMIT:
        row, size = db.execute("SELECT rowid,length(content) FROM snapshots ORDER BY rowid LIMIT 1").fetchone()
        db.execute("DELETE FROM snapshots WHERE rowid=?", (row,))
        total -= size


def copy_version(path, expected, tmp):
    try:
        copyfile(path,tmp)
    except FileNotFoundError as exc:
        with closing(database()) as db:
            row = db.execute("SELECT content FROM snapshots WHERE digest=?", (expected,)).fetchone()
        if not row:
            raise ValueError("Version unavailable on disk and in snapshot history") from exc
        tmp.write_bytes(row[0])
    if fingerprint(tmp) != expected:
        raise ValueError('Snapshot changed outside the session')


def save_link(target, link, *, capture=False):
    _LINKS[target] = link
    _LINKS.move_to_end(target)
    while len(_LINKS) > 256:
        _LINKS.popitem(last=False)
    prev, digest, current, forward = link
    future = []
    while forward and len(future) < 256:
        path, expected, forward = forward
        future.append((str(path), expected.hex()))
    payload = json.dumps([str(prev) if prev else None, digest.hex() if digest else None,
                          current.hex(), future])
    try:
        with closing(database()) as db, db:
            if capture:
                snapshot(db, prev, digest)
                snapshot(db, target, current)
            db.execute("INSERT OR REPLACE INTO links VALUES (?,?)", (str(target), payload))
            db.execute("DELETE FROM links WHERE rowid IN (SELECT rowid FROM links ORDER BY rowid DESC LIMIT -1 OFFSET 256)")
    except (OSError, sqlite3.Error, ValueError):
        # Read-only environments retain process-local undo.
        return False
    return True


def get_link(target):
    try:
        with closing(database()) as db:
            row = db.execute("SELECT payload FROM links WHERE target=?", (str(target),)).fetchone()
        if row:
            prev, digest, current, future = json.loads(row[0])
            forward = None
            for path, expected in reversed(future):
                forward = (Path(path), bytes.fromhex(expected), forward)
            return (Path(prev) if prev else None, bytes.fromhex(digest) if digest else None,
                    bytes.fromhex(current), forward)
    except (OSError, sqlite3.Error, ValueError, TypeError):
        pass
    return _LINKS.get(target)


def fingerprint(path):
    digest=sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            digest.update(chunk)
    return digest.digest()


def remember(source,target):
    source,target=Path(source).resolve(),Path(target).resolve()
    if source==target:
        return
    with _LOCK:
        return save_link(target,(source,fingerprint(source),fingerprint(target),None),capture=True)


def restore(current,output,action):
    from project_io import staged
    src=Path(current).resolve()
    if not output or Path(output).suffix!=src.suffix:
        raise ValueError('Choose a new output of the same format')
    dst=Path(output).resolve()
    with _LOCK:
        link = get_link(src)
        if link is None:
            raise ValueError('No history. Supply an explicit snapshot with other_path')
        prev,prev_hash,src_hash,forward=link
        if fingerprint(src)!=src_hash:
            raise ValueError('Score changed outside the session')
        if action=='undo':
            if prev is None:
                raise ValueError('No earlier version')
            chosen,expected=prev,prev_hash
            earlier=get_link(prev) or (None,None,None,None)
            if earlier[2]!=prev_hash:
                earlier=(None,None,None,None)
            link=(earlier[0],earlier[1],expected,(src,src_hash,forward))
        else:
            if not forward:
                raise ValueError('No later version')
            chosen,expected,rest=forward
            link=(src,src_hash,expected,rest)
        with staged(dst) as tmp:
            copy_version(chosen,expected,tmp)
        persistent = save_link(dst,link)
    return dict(status='success',path=str(dst),restored_from=str(chosen),persistent=persistent)

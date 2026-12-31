import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS members(id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT UNIQUE NOT NULL, pin TEXT NOT NULL, fails INTEGER DEFAULT 0, locked_until REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS contacts(
  id INTEGER PRIMARY KEY, phone TEXT UNIQUE, user_id TEXT UNIQUE, name TEXT NOT NULL DEFAULT '', stage TEXT NOT NULL DEFAULT 'new',
  amount INTEGER, owner_id INTEGER REFERENCES members(id) ON DELETE SET NULL, says_paid INTEGER DEFAULT 0, problem INTEGER DEFAULT 0, needs_reply INTEGER DEFAULT 0,
  remind_at REAL, remind_note TEXT, needs_date INTEGER DEFAULT 0, ask TEXT, ask_label TEXT, created_at REAL NOT NULL, last_in REAL, last_out REAL, stop INTEGER DEFAULT 0, claimed INTEGER, ignored INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY, wa_id TEXT UNIQUE, contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE, direction TEXT NOT NULL,
  body TEXT NOT NULL, ts REAL NOT NULL, label TEXT, conf REAL, corrected INTEGER DEFAULT 0, member_id INTEGER, status TEXT, via TEXT, fp TEXT);
CREATE INDEX IF NOT EXISTS m_contact ON messages(contact_id, ts);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE, ts REAL NOT NULL, member_id INTEGER,
  message_id INTEGER, what TEXT NOT NULL, before TEXT NOT NULL, after TEXT NOT NULL, undone INTEGER DEFAULT 0, entries TEXT);
CREATE TABLE IF NOT EXISTS entries(id INTEGER PRIMARY KEY, contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE, kind TEXT NOT NULL, amount INTEGER NOT NULL, note TEXT, ts REAL NOT NULL, member_id INTEGER);
CREATE INDEX IF NOT EXISTS e_contact ON entries(contact_id);
CREATE TABLE IF NOT EXISTS replies(id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rounds(id INTEGER PRIMARY KEY, body TEXT NOT NULL, ts REAL NOT NULL, member_id INTEGER);
CREATE TABLE IF NOT EXISTS round_people(round_id INTEGER NOT NULL REFERENCES rounds(id) ON DELETE CASCADE, contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE, state TEXT NOT NULL DEFAULT 'todo', ts REAL, PRIMARY KEY(round_id, contact_id));
CREATE TABLE IF NOT EXISTS names(phone TEXT, user_id TEXT, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
"""

# Columns added after the first release, for databases made before them
ADDED = (
    ("contacts", "stop INTEGER DEFAULT 0"),
    ("contacts", "claimed INTEGER"),
    ("contacts", "ignored INTEGER DEFAULT 0"),
    ("events", "entries TEXT"),
)


class DB:
    """One SQLite file, one connection, one lock. Plenty for three people."""

    def __init__(self, path, schema=SCHEMA, added=ADDED):
        self.lock = threading.RLock()
        self.c = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA journal_mode=WAL")
        self.c.execute("PRAGMA foreign_keys=ON")
        self.c.executescript(schema)
        self.depth = 0
        for table, column in added:
            if column.split()[0] not in [r["name"] for r in self.c.execute(f"PRAGMA table_info({table})")]:
                self.c.execute(f"ALTER TABLE {table} ADD COLUMN {column}")

    def close(self):
        with self.lock:
            self.c.close()

    def __enter__(self):
        self.lock.acquire()
        if self.depth == 0:
            self.c.execute("BEGIN IMMEDIATE")
        self.depth += 1
        return self

    def __exit__(self, et, ev, tb):
        self.depth -= 1
        try:
            if self.depth == 0:
                self.c.execute("ROLLBACK" if et else "COMMIT")
        finally:
            self.lock.release()

    def all(self, q, *a):
        with self.lock:
            return [dict(r) for r in self.c.execute(q, a)]

    def one(self, q, *a):
        with self.lock:
            r = self.c.execute(q, a).fetchone()
            return dict(r) if r else None

    def run(self, q, *a):
        with self.lock:
            return self.c.execute(q, a)

    def update(self, table, id, **f):
        if f:
            self.run(f"UPDATE {table} SET {','.join(k + '=?' for k in f)} WHERE id=?", *f.values(), id)

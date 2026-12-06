"""Historique du presse-papiers : base SQLite locale, recherche sans accents ni casse."""
import hashlib
import json
import sqlite3
import time
import unicodedata
import uuid
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,               -- text | image | files
    text       TEXT NOT NULL DEFAULT '',
    html       TEXT NOT NULL DEFAULT '',
    image_path TEXT NOT NULL DEFAULT '',
    files      TEXT NOT NULL DEFAULT '[]',  -- liste JSON de chemins
    title      TEXT NOT NULL DEFAULT '',    -- nom d'un texte épinglé écrit à la main
    info       TEXT NOT NULL DEFAULT '',    -- ex. « 1280 × 720 »
    source     TEXT NOT NULL DEFAULT '',    -- application d'origine
    search     TEXT NOT NULL DEFAULT '',    -- texte normalisé pour la recherche
    digest     TEXT NOT NULL UNIQUE,        -- empreinte du contenu : un même contenu n'existe qu'une fois
    created    REAL NOT NULL,
    used       REAL NOT NULL,
    pinned     INTEGER NOT NULL DEFAULT 0,
    pin_order  REAL
);
CREATE INDEX IF NOT EXISTS idx_items_used ON items (used DESC);
CREATE INDEX IF NOT EXISTS idx_items_pinned ON items (pinned, pin_order);
"""

FILTERS = {
    "all": "",
    "pinned": "pinned = 1",
    "text": "kind = 'text'",
    "images": "kind = 'image'",
    "links": "kind = 'text' AND (text LIKE 'http://%' OR text LIKE 'https://%' OR text LIKE 'www.%') "
             "AND instr(trim(text), char(10)) = 0",
    "files": "kind = 'files'",
}


def normalize(s):
    """Minuscules sans accents : « Éléphant » et « elephant » se trouvent mutuellement."""
    return "".join(c for c in unicodedata.normalize("NFKD", (s or "").casefold()) if not unicodedata.combining(c))


def digest_of(*parts):
    h = hashlib.sha1()
    for p in parts:
        h.update(p if isinstance(p, bytes) else str(p).encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    # --- lecture
    @staticmethod
    def _row(r):
        d = dict(r)
        d["files"] = json.loads(d["files"] or "[]")
        d["pinned"] = bool(d["pinned"])
        return d

    def get(self, item_id):
        r = self.db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return self._row(r) if r else None

    def count(self, pinned=None):
        sql = "SELECT COUNT(*) FROM items" + ("" if pinned is None else f" WHERE pinned = {1 if pinned else 0}")
        return self.db.execute(sql).fetchone()[0]

    def search(self, query="", mode="all", limit=400):
        """Éléments récents d'abord, les épinglés en tête (dans l'ordre où on les a épinglés).
        Tous les mots de la recherche doivent apparaître."""
        where, params = [], []
        if FILTERS.get(mode):
            where.append(FILTERS[mode])
        for token in normalize(query).split():
            where.append("search LIKE ? ESCAPE '\\'")
            params.append("%" + token.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        sql = "SELECT * FROM items" + (" WHERE " + " AND ".join(where) if where else "")
        sql += " ORDER BY pinned DESC, CASE WHEN pinned = 1 THEN pin_order END ASC, used DESC LIMIT ?"
        return [self._row(r) for r in self.db.execute(sql, (*params, limit)).fetchall()]

    # --- écriture
    def add(self, kind, text="", html="", image_path="", files=None, source="", info="", digest=None):
        """Ajoute un élément, ou le remonte en tête s'il existe déjà (même contenu)."""
        files = files or []
        digest = digest or digest_of(kind, text, image_path, json.dumps(files))
        now = time.time()
        row = self.db.execute("SELECT id FROM items WHERE digest = ?", (digest,)).fetchone()
        if row:
            self.db.execute("UPDATE items SET used = ?, source = CASE WHEN ? != '' THEN ? ELSE source END WHERE id = ?",
                            (now, source, source, row["id"]))
            self.db.commit()
            return row["id"]
        names = " ".join(Path(f).name for f in files)
        cur = self.db.execute(
            "INSERT INTO items (kind, text, html, image_path, files, info, source, search, digest, created, used) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (kind, text, html, image_path, json.dumps(files), info, source,
             normalize(f"{text} {names} {source} {info}"), digest, now, now))
        self.db.commit()
        return cur.lastrowid

    def add_snippet(self, title, text):
        """Texte épinglé écrit à la main (adresse, phrase type...)."""
        now = time.time()
        cur = self.db.execute(
            "INSERT INTO items (kind, text, title, source, search, digest, created, used, pinned, pin_order) "
            "VALUES ('text', ?, ?, 'Écrit à la main', ?, ?, ?, ?, 1, ?)",
            (text, title, normalize(f"{title} {text}"), "snippet:" + uuid.uuid4().hex, now, now, now))
        self.db.commit()
        return cur.lastrowid

    def update_text(self, item_id, title, text):
        self.db.execute("UPDATE items SET title = ?, text = ?, html = '', search = ? WHERE id = ?",
                        (title, text, normalize(f"{title} {text}"), item_id))
        self.db.commit()

    def pin(self, item_id, on=True):
        self.db.execute("UPDATE items SET pinned = ?, pin_order = ? WHERE id = ?",
                        (1 if on else 0, time.time() if on else None, item_id))
        self.db.commit()

    def touch(self, item_id):
        self.db.execute("UPDATE items SET used = ? WHERE id = ?", (time.time(), item_id))
        self.db.commit()

    def delete(self, item_id):
        item = self.get(item_id)
        self.db.execute("DELETE FROM items WHERE id = ?", (item_id,))
        self.db.commit()
        if item:
            self._remove_image(item)

    def clear(self, keep_pinned=True):
        rows = self.db.execute("SELECT * FROM items" + (" WHERE pinned = 0" if keep_pinned else "")).fetchall()
        self.db.execute("DELETE FROM items" + (" WHERE pinned = 0" if keep_pinned else ""))
        self.db.commit()
        for r in rows:
            self._remove_image(self._row(r))
        return len(rows)

    def trim(self, max_items):
        """Garde les `max_items` éléments non épinglés les plus récents."""
        rows = self.db.execute("SELECT * FROM items WHERE pinned = 0 ORDER BY used DESC LIMIT -1 OFFSET ?",
                               (max_items,)).fetchall()
        for r in rows:
            self.db.execute("DELETE FROM items WHERE id = ?", (r["id"],))
            self._remove_image(self._row(r))
        if rows:
            self.db.commit()
        return len(rows)

    @staticmethod
    def _remove_image(item):
        if item["kind"] == "image" and item["image_path"]:
            try:
                Path(item["image_path"]).unlink(missing_ok=True)
            except OSError:
                pass

    def close(self):
        self.db.close()

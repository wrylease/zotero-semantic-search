"""Build or update the note index.  Usage: python index.py <path to zotero.sqlite>"""
import hashlib, shutil, sqlite3, sys
from html.parser import HTMLParser
from common import HERE, INDEX, MODEL_TAG, DOC_PREFIX, embed

class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
    def handle_starttag(self, tag, attrs):
        if tag in ("p", "div", "br", "li", "h1", "h2", "h3", "tr", "blockquote"):
            self.parts.append(" ")
    def handle_data(self, data):
        self.parts.append(data)

def plain(html):
    p = Text()
    p.feed(html or "")
    p.close()
    return " ".join("".join(p.parts).split())

def chunks(text, size=600, overlap=50):
    w = text.split()
    return [" ".join(w[i:i+size]) for i in range(0, max(len(w)-overlap, 1), size-overlap)]

SQL = """
SELECT g.groupID, n.key, p.itemID, p.key, t.note
FROM itemNotes t
JOIN items n ON n.itemID = t.itemID
JOIN items p ON p.itemID = t.parentItemID
LEFT JOIN groups g ON g.libraryID = n.libraryID
WHERE t.itemID NOT IN (SELECT itemID FROM deletedItems)
  AND p.itemID NOT IN (SELECT itemID FROM deletedItems)
"""

def read_notes(source):
    copy = HERE / "zotero_copy.sqlite"
    shutil.copyfile(source, copy)      # the original is never opened
    try:
        db = sqlite3.connect(copy)
        try:
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                sys.exit("The copy is damaged. Close Zotero and run again.")
            return db.execute(SQL).fetchall()
        finally:
            db.close()
    finally:
        copy.unlink()

def main(source):
    notes = read_notes(source)
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(INDEX)
    db.execute("""CREATE TABLE IF NOT EXISTS chunks(ident TEXT, n INTEGER, item_id INTEGER,
        parent_key TEXT, group_id INTEGER, hash TEXT, text TEXT, vec BLOB, PRIMARY KEY(ident, n))""")
    old = dict(db.execute("SELECT ident, hash FROM chunks"))
    live, changed = set(), 0
    for group, note_key, item_id, parent_key, html in notes:
        text = plain(html)
        if not text:
            continue
        ident = f"{group or 0}/{note_key}"
        live.add(ident)
        digest = hashlib.sha1(f"{MODEL_TAG}|{parent_key}|{text}".encode()).hexdigest()
        if old.get(ident) == digest:
            db.execute("UPDATE chunks SET item_id=? WHERE ident=?", (item_id, ident))
            continue
        parts = chunks(text)
        vecs = []
        for i in range(0, len(parts), 8):
            vecs.extend(embed([DOC_PREFIX + p for p in parts[i:i+8]]))
        with db:                        # one transaction per note, so a stop is safe
            db.execute("DELETE FROM chunks WHERE ident=?", (ident,))
            db.executemany("INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?)",
                [(ident, i, item_id, parent_key, group, digest, p, v.tobytes())
                 for i, (p, v) in enumerate(zip(parts, vecs))])
        changed += 1
        if changed % 100 == 0:
            print(f"{changed} notes embedded...")
    gone = set(old) - live
    db.executemany("DELETE FROM chunks WHERE ident=?", [(g,) for g in gone])
    db.commit()
    db.close()
    print(f"Done: {len(live)} notes, {changed} embedded, {len(gone)} removed. Index: {INDEX}")

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])

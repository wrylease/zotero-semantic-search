"""Build or update the index of Zotero notes and annotations."""
import argparse, hashlib, re, shutil, sqlite3, sys
from html.parser import HTMLParser
from common import HERE, INDEX, MODEL_TAG, DOC_PREFIX, embed, is_annotation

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

BATCH = 8    # texts per request to the embedding server

# Rows: group, key, item_id, parent_key, note HTML. A standalone note is its own parent.
NOTES_SQL = """
SELECT g.groupID, n.key, COALESCE(p.itemID, n.itemID), COALESCE(p.key, n.key), t.note
FROM itemNotes t
JOIN items n ON n.itemID = t.itemID
JOIN itemTypes y ON y.itemTypeID = n.itemTypeID AND y.typeName = 'note'
LEFT JOIN items p ON p.itemID = t.parentItemID
LEFT JOIN groups g ON g.libraryID = n.libraryID
WHERE t.itemID NOT IN (SELECT itemID FROM deletedItems)
  AND (p.itemID IS NULL OR p.itemID NOT IN (SELECT itemID FROM deletedItems))
"""

# Rows: group, key, item_id, parent_key, PDF key, marked text, comment.
# The parent is the paper, or the PDF itself when it has no parent item.
ANNOTATIONS_SQL = """
SELECT g.groupID, n.key, COALESCE(p.itemID, a.itemID), COALESCE(p.key, a.key), a.key,
       t.text, t.comment
FROM itemAnnotations t
JOIN items n ON n.itemID = t.itemID
JOIN itemAttachments f ON f.itemID = t.parentItemID
JOIN items a ON a.itemID = f.itemID
LEFT JOIN items p ON p.itemID = f.parentItemID
LEFT JOIN groups g ON g.libraryID = n.libraryID
WHERE t.itemID NOT IN (SELECT itemID FROM deletedItems)
  AND a.itemID NOT IN (SELECT itemID FROM deletedItems)
  AND (p.itemID IS NULL OR p.itemID NOT IN (SELECT itemID FROM deletedItems))
"""

def annotation_text(marked, comment):
    # The comment goes first so that a long highlight cannot push it out of the preview
    comment = " ".join(re.sub(r"</?(?:i|b|sub|sup)>", "", comment or "").split())
    marked = " ".join((marked or "").split())
    parts = (("Comment", comment), ("Highlight", marked))
    return " ".join(f"{label}: {value}" for label, value in parts if value)

def read_items(source, include):
    """Return (ident, item_id, parent_key, group, text) for everything to be indexed."""
    copy = HERE / "zotero_copy.sqlite"
    shutil.copyfile(source, copy)      # the original is never opened
    try:
        db = sqlite3.connect(copy)
        try:
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                sys.exit("The copy is damaged. Close Zotero and run again.")
            items = []
            if include in ("notes", "both"):
                for group, key, item_id, parent_key, html in db.execute(NOTES_SQL):
                    items.append((f"{group or 0}/{key}", item_id, parent_key, group, plain(html)))
            if include in ("annotations", "both"):
                for group, key, item_id, parent_key, pdf_key, marked, comment in db.execute(ANNOTATIONS_SQL):
                    # A third part in ident marks an annotation and names its PDF
                    items.append((f"{group or 0}/{key}/{pdf_key}", item_id, parent_key, group,
                                  annotation_text(marked, comment)))
            return [item for item in items if item[-1]]
        finally:
            db.close()
    finally:
        copy.unlink()

def save(db, batch):
    """Embed the chunks of several items together, then store them in one transaction."""
    texts = [DOC_PREFIX + p for *_, parts in batch for p in parts]
    vecs = iter([v for i in range(0, len(texts), BATCH) for v in embed(texts[i:i+BATCH])])
    with db:                            # whole items only, so a stop is safe
        for ident, item_id, parent_key, group, digest, parts in batch:
            db.execute("DELETE FROM chunks WHERE ident=?", (ident,))
            db.executemany("INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?)",
                [(ident, n, item_id, parent_key, group, digest, p, next(vecs).tobytes())
                 for n, p in enumerate(parts)])

def main(source, include="both"):
    items = read_items(source, include)
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(INDEX)
    db.execute("""CREATE TABLE IF NOT EXISTS chunks(ident TEXT, n INTEGER, item_id INTEGER,
        parent_key TEXT, group_id INTEGER, hash TEXT, text TEXT, vec BLOB, PRIMARY KEY(ident, n))""")
    old = dict(db.execute("SELECT ident, hash FROM chunks"))
    live, batch, queued, changed = set(), [], 0, 0
    for ident, item_id, parent_key, group, text in items:
        live.add(ident)
        digest = hashlib.sha1(f"{MODEL_TAG}|{parent_key}|{text}".encode()).hexdigest()
        if old.get(ident) == digest:
            db.execute("UPDATE chunks SET item_id=? WHERE ident=?", (item_id, ident))
            continue
        parts = chunks(text)
        batch.append((ident, item_id, parent_key, group, digest, parts))
        queued += len(parts)
        if queued >= BATCH:
            save(db, batch)
            if (changed + len(batch)) // 100 > changed // 100:
                print(f"{changed + len(batch)} entries embedded...")
            changed += len(batch)
            batch, queued = [], 0
    if batch:
        save(db, batch)
        changed += len(batch)
    gone = set(old) - live              # includes any type left out this time
    db.executemany("DELETE FROM chunks WHERE ident=?", [(g,) for g in gone])
    db.commit()
    db.close()
    annotations = sum(map(is_annotation, live))
    print(f"Done: {len(live) - annotations} notes, {annotations} annotations, "
          f"{changed} embedded, {len(gone)} removed. Index: {INDEX}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="path to zotero.sqlite")
    parser.add_argument("--include", choices=("notes", "annotations", "both"), default="both",
                        help="what the index should contain (default: both)")
    args = parser.parse_args()
    main(args.source, args.include)

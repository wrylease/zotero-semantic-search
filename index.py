"""Build or update the index of Zotero titles (with abstracts), notes and annotations."""
import argparse, hashlib, re, shutil, sqlite3, sys
from collections import Counter, namedtuple
from datetime import datetime
from html.parser import HTMLParser
from common import HERE, INDEX, MODEL_TAG, DOC_PREFIX, TYPES, columns, count_tokens, embed

BATCH = 8    # texts per request to the embedding server
MAX_TOKENS = 1500    # longest text sent for embedding; safely below the server's 2048

# One thing to index. title is set for "titles" only, pdf_key for annotations only.
Entry = namedtuple("Entry", "type ident item_id parent_key group pdf_key title text")

# ---------- text ----------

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
    """Text of a note."""
    p = Text()
    p.feed(html or "")
    p.close()
    return squeeze("".join(p.parts))

def squeeze(text):
    return " ".join(str(text or "").split())

def tidy(text):
    """Remove the few formatting tags Zotero allows in titles, abstracts and comments."""
    return squeeze(re.sub(r"</?(?:i|b|sub|sup|span)\b[^<>]*>", "", str(text or "")))

def chunks(text, size=600, overlap=50):
    w = text.split()
    return [" ".join(w[i:i+size]) for i in range(0, max(len(w)-overlap, 1), size-overlap)]

def fit(prefix, chunk):
    """Halve a chunk until the model counts every part as short enough."""
    text = prefix + chunk
    # A token covers at least one byte, so short texts need no check
    if len(chunk) < 100 or len(text.encode()) <= MAX_TOKENS or count_tokens(text) <= MAX_TOKENS:
        return [chunk]
    middle = len(chunk) // 2
    cut = chunk.rfind(" ", middle // 2, middle) + 1 or middle    # at a space if there is one
    return fit(prefix, chunk[:cut].strip()) + fit(prefix, chunk[cut:].strip())

def pieces(entry):
    """(text to store, text to embed) for each chunk of an entry."""
    if entry.title and entry.text:
        heading, body = entry.title[:500], entry.text    # the heading is repeated on every chunk
    else:
        heading, body = None, entry.title or entry.text
    prefix = DOC_PREFIX.format(heading or "none")
    shown = f"{heading} — " if heading else ""
    return [(shown + part, prefix + part) for c in chunks(body) for part in fit(prefix, c)]

# ---------- reading Zotero ----------

# Items whose Date Added falls in the range. Zotero stores it in UTC; the range is in local days.
DATED_SQL = "SELECT itemID FROM items WHERE date(dateAdded, 'localtime') BETWEEN ? AND ?"

# Everything that is not in the Trash and not an RSS feed item. All queries below start here.
LIVE_SQL = """
CREATE TEMP TABLE live AS
SELECT i.itemID AS id, i.key AS key, g.groupID AS grp, y.typeName AS kind
FROM items i
JOIN itemTypes y ON y.itemTypeID = i.itemTypeID
LEFT JOIN groups g ON g.libraryID = i.libraryID
WHERE i.itemID NOT IN (SELECT itemID FROM deletedItems)
  AND i.itemID NOT IN (SELECT itemID FROM feedItems);
CREATE INDEX temp.live_id ON live(id);
"""

# Each query returns: group, key, item_id, parent_key, pdf_key, then its own text columns.
QUERIES = {
    # Cases, statutes and emails keep their title under another field name
    "titles": """
SELECT i.grp, i.key, i.id, i.key, NULL,
       MAX(CASE WHEN f.fieldName <> 'abstractNote' THEN v.value END),
       MAX(CASE WHEN f.fieldName = 'abstractNote' THEN v.value END)
FROM live i
JOIN itemData d ON d.itemID = i.id
JOIN fields f ON f.fieldID = d.fieldID
    AND f.fieldName IN ('title', 'caseName', 'nameOfAct', 'subject', 'abstractNote')
JOIN itemDataValues v ON v.valueID = d.valueID
WHERE i.kind NOT IN ('note', 'attachment', 'annotation')
GROUP BY i.id
""",
    # A standalone note is its own parent
    "notes": """
SELECT n.grp, n.key, COALESCE(p.id, n.id), COALESCE(p.key, n.key), NULL, t.note
FROM itemNotes t
JOIN live n ON n.id = t.itemID AND n.kind = 'note'
LEFT JOIN live p ON p.id = t.parentItemID
WHERE t.parentItemID IS NULL OR p.id IS NOT NULL
""",
    # The parent is the paper, or the PDF itself when it has no parent item
    "annotations": """
SELECT n.grp, n.key, COALESCE(p.id, a.id), COALESCE(p.key, a.key), a.key, t.text, t.comment
FROM itemAnnotations t
JOIN live n ON n.id = t.itemID
JOIN itemAttachments f ON f.itemID = t.parentItemID
JOIN live a ON a.id = f.itemID
LEFT JOIN live p ON p.id = f.parentItemID
WHERE f.parentItemID IS NULL OR p.id IS NOT NULL
""",
}

def annotation_text(marked, comment):
    # The comment goes first so that a long highlight cannot push it out of the preview
    parts = (("Comment", tidy(comment)), ("Highlight", squeeze(marked)))
    return " ".join(f"{label}: {value}" for label, value in parts if value)

# Turns a query's text columns into (title, text)
CONTENT = {
    "titles": lambda title, abstract: (tidy(title), tidy(abstract)),
    "notes": lambda html: (None, plain(html)),
    "annotations": lambda marked, comment: (None, annotation_text(marked, comment)),
}

def read_entries(source, include, start=None, end=None):
    copy = HERE / "zotero_copy.sqlite"
    shutil.copyfile(source, copy)      # the original is never opened
    try:
        db = sqlite3.connect(copy)
        try:
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                sys.exit("The copy is damaged. Close Zotero and run again.")
            db.executescript(LIVE_SQL)
            # Checked against item_id, so notes and annotations follow their paper's date
            dated = {i for i, in db.execute(DATED_SQL, (start or "0000-01-01", end or "9999-12-31"))}
            entries = []
            for kind in TYPES:
                if kind not in include:
                    continue
                for group, key, item_id, parent_key, pdf_key, *values in db.execute(QUERIES[kind]):
                    if item_id not in dated:
                        continue
                    title, text = CONTENT[kind](*values)
                    if title or text:
                        entries.append(Entry(kind, f"{group or 0}/{key}", item_id, parent_key,
                                             group, pdf_key, title, text))
            return entries
        finally:
            db.close()
    finally:
        copy.unlink()

# ---------- the index ----------

SCHEMA = """CREATE TABLE IF NOT EXISTS chunks(ident TEXT, type TEXT, n INTEGER, item_id INTEGER,
    parent_key TEXT, group_id INTEGER, pdf_key TEXT, hash TEXT, text TEXT, vec BLOB,
    PRIMARY KEY(ident, n))"""
INSERT = "INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?,?,?)"

def convert(db):
    """Move an index from an earlier version into the current layout, keeping its embeddings."""
    with db:
        db.execute("BEGIN")            # all or nothing
        db.execute("ALTER TABLE chunks RENAME TO earlier")
        db.execute(SCHEMA)
        rows = db.execute("SELECT ident, n, item_id, parent_key, group_id, hash, text, vec FROM earlier")
        for ident, n, item_id, parent_key, group, digest, text, vec in rows.fetchall():
            # Earlier annotation idents were group/key/PDF key
            prefix, key, *pdf = ident.split("/")
            db.execute(INSERT, (f"{prefix}/{key}", "annotations" if pdf else "notes", n, item_id,
                                parent_key, group, pdf[0] if pdf else None, digest, text, vec))
        db.execute("DROP TABLE earlier")

def open_index():
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(INDEX)
    found = columns(db)
    if found and "type" not in found:
        convert(db)
    db.execute(SCHEMA)
    return db

def save(db, batch):
    """Embed the chunks of several entries together, then store them in one transaction."""
    texts = [to_embed for _, _, parts in batch for _, to_embed in parts]
    vecs = iter([v for i in range(0, len(texts), BATCH) for v in embed(texts[i:i+BATCH])])
    with db:                            # whole entries only, so a stop is safe
        for e, digest, parts in batch:
            db.execute("DELETE FROM chunks WHERE ident=?", (e.ident,))
            db.executemany(INSERT,
                [(e.ident, e.type, n, e.item_id, e.parent_key, e.group, e.pdf_key, digest, text,
                  next(vecs).tobytes()) for n, (text, _) in enumerate(parts)])

def main(source, include=TYPES, start=None, end=None):
    entries = read_entries(source, include, start, end)
    db = open_index()
    old = {ident: (digest, item_id) for ident, digest, item_id
           in db.execute("SELECT ident, hash, item_id FROM chunks")}

    todo = []
    for e in entries:
        content = e.text if e.title is None else f"{e.title}|{e.text}"
        digest = hashlib.sha1(f"{MODEL_TAG}|{e.parent_key}|{content}".encode()).hexdigest()
        known = old.get(e.ident)
        if not known or known[0] != digest:
            todo.append((e, digest, pieces(e)))
        elif known[1] != e.item_id:
            db.execute("UPDATE chunks SET item_id=? WHERE ident=?", (e.item_id, e.ident))
    db.commit()

    gone = set(old) - {e.ident for e in entries}      # includes any type left out this time
    db.executemany("DELETE FROM chunks WHERE ident=?", [(g,) for g in gone])
    db.commit()

    if todo:
        print(f"{len(todo)} entries to embed.")
    batch, size = [], 0
    for done, job in enumerate(todo, 1):
        batch.append(job)
        size += len(job[2])
        if size >= BATCH or done == len(todo):
            save(db, batch)
            batch, size = [], 0
        if done % 500 == 0:
            print(f"{done} of {len(todo)}...")
    db.close()

    counts = Counter(e.type for e in entries)
    print(f"Done: {', '.join(f'{counts[t]} {t}' for t in TYPES)}, "
          f"{len(todo)} embedded, {len(gone)} removed. Index: {INDEX}")

def day(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a valid YYYY-MM-DD date: {value!r}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", help="path to zotero.sqlite")
    parser.add_argument("--include", nargs="+", choices=TYPES, default=TYPES,
                        help="one or more types for the index to contain (default: all). "
                             "titles includes abstracts")
    parser.add_argument("--start-date", type=day, metavar="YYYY-MM-DD",
                        help="only items with a Date Added on or after this day")
    parser.add_argument("--end-date", type=day, metavar="YYYY-MM-DD",
                        help="only items with a Date Added on or before this day")
    args = parser.parse_args()
    if args.start_date and args.end_date and args.start_date > args.end_date:
        parser.error("--start-date is later than --end-date")
    main(args.source, args.include, args.start_date, args.end_date)

"""Shared settings, embedding call and search."""
import json, os, sqlite3, urllib.parse, urllib.request
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
# NOTES_INDEX: full path, or a path relative to this folder
INDEX = HERE / (os.environ.get("NOTES_INDEX") or "notes_index.sqlite")
URL = os.environ.get("EMBED_URL", "http://127.0.0.1:8081/v1/embeddings")
MODEL_TAG = "embeddinggemma-2-q8"   # change this to force a full re-index
QUERY_PREFIX = "task: search result | query: "
DOC_PREFIX = "title: {} | text: "   # {} is the title, or "none"

TYPES = ("titles", "notes", "annotations")   # "titles" includes abstracts
MATCHES_PER_RESULT = 3

def post(url, payload):
    req = urllib.request.Request(url, json.dumps(payload).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)

def count_tokens(text):
    reply = post(urllib.parse.urljoin(URL, "/tokenize"), {"content": text, "add_special": True})
    return len(reply["tokens"])

def embed(texts):
    data = post(URL, {"input": texts})["data"]
    v = np.array([d["embedding"] for d in sorted(data, key=lambda d: d["index"])], np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)

def columns(db):
    return [c[1] for c in db.execute("PRAGMA table_info(chunks)")]

def search(query, limit=8, types=None):
    """Return the best matching papers (or standalone notes), each with its best matches."""
    wanted = [t for t in TYPES if t in (types or TYPES)]
    if not wanted:
        return f"Unknown type. Choose from: {', '.join(TYPES)}."
    if not INDEX.exists():
        return f"No index at {INDEX}. Run index.py or check NOTES_INDEX."
    db = sqlite3.connect(INDEX)
    try:
        if "type" not in columns(db):
            return "The index is empty or from an earlier version. Run index.py to update it."
        # Rank on vectors alone; text is read only for the matches that are shown
        rows = db.execute("SELECT rowid, ident, group_id, parent_key, vec FROM chunks "
                          f"WHERE type IN ({','.join('?' * len(wanted))})", wanted).fetchall()
        if not rows:
            return f"Nothing in the index for: {', '.join(wanted)}. Check the --include option used with index.py."
        matrix = np.frombuffer(b"".join(r[4] for r in rows), np.float32).reshape(len(rows), -1)
        scores = matrix @ embed([QUERY_PREFIX + query])[0]

        limit = max(1, min(limit, 25))
        results = {}            # (group, parent key) -> {ident: (rowid, score)}, best first
        for i in np.argsort(-scores):
            rowid, ident, group, key, _ = rows[i]
            if (group, key) not in results:
                if len(results) == limit:
                    continue
                results[group, key] = {}
            matches = results[group, key]
            if ident not in matches and len(matches) < MATCHES_PER_RESULT:
                matches[ident] = (rowid, scores[i])

        out = []
        for (group, key), matches in results.items():
            lib = f"groups/{group}" if group else "library"
            lines = []
            for ident, (rowid, score) in matches.items():
                kind, item_id, pdf_key, text = db.execute(
                    "SELECT type, item_id, pdf_key, text FROM chunks WHERE rowid=?", (rowid,)).fetchone()
                lines.append(f"   - {kind[:-1]} ({score:.2f}): {text[:300]}")
                if pdf_key:
                    own_key = ident.split("/")[1]
                    lines.append(f"     open annotation: zotero://open-pdf/{lib}/items/{pdf_key}?annotation={own_key}")
            best = next(iter(matches.values()))[1]
            out.append("\n".join(
                [f"{len(out)+1}. itemID {item_id} | key {key} | score {best:.2f}",
                 f"   select: zotero://select/{lib}/items/{key}", *lines]))
        return "\n".join(out)
    finally:
        db.close()

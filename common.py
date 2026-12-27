"""Shared settings, embedding call and search."""
import json, os, sqlite3, urllib.request
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
# NOTES_INDEX: full path, or a path relative to this folder
INDEX = HERE / (os.environ.get("NOTES_INDEX") or "notes_index.sqlite")
URL = os.environ.get("EMBED_URL", "http://127.0.0.1:8081/v1/embeddings")
MODEL_TAG = "embeddinggemma-2-q8"   # change this to force a full re-index
QUERY_PREFIX = "task: search result | query: "
DOC_PREFIX = "title: none | text: "

def embed(texts):
    req = urllib.request.Request(URL, json.dumps({"input": texts}).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = json.load(r)["data"]
    v = np.array([d["embedding"] for d in sorted(data, key=lambda d: d["index"])], np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)

def is_annotation(ident):
    return ident.count("/") == 2          # group/key/PDF key; notes are group/key

def search(query, limit=8, kind="all"):
    if not INDEX.exists():
        return f"No index at {INDEX}. Run index.py or check NOTES_INDEX."
    db = sqlite3.connect(INDEX)
    rows = db.execute("SELECT ident, item_id, parent_key, group_id, text, vec FROM chunks").fetchall()
    db.close()
    if not rows:
        return "The index is empty."
    if kind != "all":                     # filter before ranking, so the limit is still filled
        rows = [r for r in rows if is_annotation(r[0]) == (kind == "annotations")]
        if not rows:
            return f"There are no {kind} in the index. Check the --include option used with index.py."
    matrix = np.frombuffer(b"".join(r[5] for r in rows), np.float32).reshape(len(rows), -1)
    scores = matrix @ embed([QUERY_PREFIX + query])[0]
    out, seen = [], set()
    for i in np.argsort(-scores):
        ident, item_id, key, group, text, _ = rows[i]
        if ident in seen:
            continue
        seen.add(ident)
        lib = f"groups/{group}" if group else "library"
        label, links = "note", f"zotero://select/{lib}/items/{key}"
        if is_annotation(ident):
            _, own_key, pdf_key = ident.split("/")
            label = "annotation"
            links = (f"open annotation: zotero://open-pdf/{lib}/items/{pdf_key}?annotation={own_key}\n"
                     f"   select parent: {links}")
        out.append(f"{len(out)+1}. {label} | itemID {item_id} | key {key} | score {scores[i]:.2f}\n"
                   f"   {links}\n   {text[:300]}")
        if len(out) >= max(1, min(limit, 25)):
            break
    return "\n".join(out)

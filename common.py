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

def search(query, limit=8):
    if not INDEX.exists():
        return f"No index at {INDEX}. Run index.py or check NOTES_INDEX."
    db = sqlite3.connect(INDEX)
    rows = db.execute("SELECT ident, item_id, parent_key, group_id, text, vec FROM chunks").fetchall()
    db.close()
    if not rows:
        return "The index is empty."
    matrix = np.frombuffer(b"".join(r[5] for r in rows), np.float32).reshape(len(rows), -1)
    scores = matrix @ embed([QUERY_PREFIX + query])[0]
    out, seen = [], set()
    for i in np.argsort(-scores):
        ident, item_id, key, group, text, _ = rows[i]
        if ident in seen:
            continue
        seen.add(ident)
        lib = f"groups/{group}" if group else "library"
        out.append(f"{len(out)+1}. itemID {item_id} | key {key} | score {scores[i]:.2f}\n"
                   f"   zotero://select/{lib}/items/{key}\n   {text[:300]}")
        if len(out) >= max(1, min(limit, 25)):
            break
    return "\n".join(out)

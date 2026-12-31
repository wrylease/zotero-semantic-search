# Zotero Notes Search (MCP server)

Search your Zotero titles, abstracts, notes and PDF annotations **by meaning**, not just exact words, using models that run on your own computer. A search for "sleep and memory" can find a note that says "consolidation during slow-wave rest".

**You choose what gets indexed and what gets searched:** `titles`, `notes`, `annotations`, or any combination. **The `titles` option always includes abstracts**, both when indexing and when searching. See [Choose what to index](#choose-what-to-index) and [Choose what to search](#choose-what-to-search).

You can also keep the index small by [indexing only items added to your library between certain dates](#limit-by-date-added).

No part of this tool or workflow touches the system drive. You can choose where every new file goes so you can remove every trace of this software at any time.


---
<img src="snapshot-1.png" width="100%">
---


## How it works

1. `index.py` copies your `zotero.sqlite`, reads your titles, abstracts, notes and annotations from the copy, and turns each one into a list of numbers (an *embedding*) that represents its meaning. The copy is deleted. 
2. The embeddings are saved in a small separate file, `notes_index.sqlite`.
3. `server.py` gives your chat model one tool, `search_notes`, which compares your query with those embeddings.

The original `zotero.sqlite` is never touched. Your Zotero database is only ever read in order to copy it.

**Covered,** in your personal and group libraries:

| Type | What it contains |
| --- | --- |
| `titles` | The title **and abstract** of each item, whether or not it has notes or annotations |
| `notes` | Notes attached to items, and standalone notes |
| `annotations` | Highlighted or underlined text and annotation comments, as stored in your Zotero database |

**Not covered:** the full text of PDFs, titles of PDFs that have no parent item, RSS feed items, and anything in the Trash.

## What you need

- [Zotero](https://www.zotero.org/) 6 or newer
- Python 3.10 or newer
- A recent [llama.cpp release](https://github.com/ggml-org/llama.cpp/releases) (for `llama-server`)
- The EmbeddingGemma 2 model file (about 300 MB at Q8)
- A chat model that supports tool calling

## Setup

### 1. Get the files

At Github, choose **Code → Download ZIP** and unzip it, or clone the repository. Put the folder on the drive where you want everything to live. All commands below are run **from inside this folder**.


### 2. Download the embedding model

From [ggml-org/embeddinggemma-2-GGUF](https://huggingface.co/ggml-org/embeddinggemma-2-GGUF), open **Files** and download the `Q8_0` `.gguf` file. You do **not** need any file starting with `mmproj` (those are for images and audio).

In the commands below, replace `/path/to/embeddinggemma-2-Q8_0.gguf` with the location and file name you prefer.


### 3. Install the Python packages

This creates a private environment inside the folder.

**Windows (PowerShell)**

    python -m venv .venv-win
    .venv-win\Scripts\python.exe -m pip install --no-cache-dir -r requirements.txt

If `python` is not on your PATH (for example, a portable install), use its full path, such as `D:\path\to\python.exe`. The Windows "embeddable package" of Python does not include `venv` or `pip`, so use a full or portable distribution.

**Linux**

    python3 -m venv --copies .venv-linux
    .venv-linux/bin/python -m pip install --no-cache-dir -r requirements.txt

On Debian and Ubuntu based systems you may first need `sudo apt install python3-venv`.


### 4. Start the embedding server

Leave this running in its own terminal. It is needed for both indexing and searching. For Windows:

    llama-server.exe -m /path/to/embeddinggemma-2-Q8_0.gguf --embeddings --pooling mean -c 2048 -b 2048 -ub 2048 -np 1 --port 8081

On Linux, the program is `llama-server`, the rest is the same. To check it, open <http://127.0.0.1:8081/health> in a browser. You should see `{"status":"ok"}`.


### 5. Find your Zotero database

In Zotero, open **Edit → Settings → Advanced → Files and Folders → Show Data Directory** (on macOS, Settings is in the Zotero menu). You want the file `zotero.sqlite` in that folder.


### 6. Build the index

**Close Zotero first**, so the copy is complete.

**Updating from an earlier version?** First copy your old program files and `notes_index.sqlite` somewhere safe, in case you want to go back. Then replace the program files, run `index.py` as below, and restart your chat server. The index is converted automatically and existing embeddings are kept. `--include both` no longer exists: use `--include notes annotations`.

Windows:

    .venv-win\Scripts\python.exe index.py "C:\path-to\your-zotero-data\zotero.sqlite"

Linux:

    .venv-linux/bin/python index.py ~/Zotero/zotero.sqlite

A successful run ends with a line like this:

    Done: 950 titles, 412 notes, 2310 annotations, 3672 embedded, 0 removed. Index: /.../notes_index.sqlite

With a large library the first run can take a long time. It shows its progress, and if it is stopped, the next run carries on with what is left.

#### Choose what to index

Add `--include`, followed by one or more types, **after the database path**:

| Example | What the index will contain |
| --- | --- |
| `--include titles` | Titles and abstracts only |
| `--include titles notes` | Titles, abstracts and notes |
| `--include notes annotations` | Notes and annotations, no titles or abstracts |
| (option left out) | All three |

For example, on Linux:

    .venv-linux/bin/python index.py ~/Zotero/zotero.sqlite --include titles notes

**The index always matches your latest choice.** The choice is not remembered, so give the same option every time you run `index.py`. Leaving a type out removes it from the index, and adding it back means embedding it again.

#### Limit by date added

Use `--start-date` and `--end-date` to index only part of your library. Write dates as `YYYY-MM-DD`.

> **These dates refer to Zotero's `Date Added` field: when the item was added to your library. They do NOT refer to the item's `Date` field (when the book or article was published).** A book published in 1950 that you added last week counts as added last week.

| Example | Items indexed |
| --- | --- |
| `--start-date 2025-01-01` | Added on or after 1 January 2025 |
| `--end-date 2024-12-31` | Added on or before 31 December 2024 |
| `--start-date 2025-01-01 --end-date 2025-06-30` | Added from 1 January to 30 June 2025, both days included |

For example, on Linux, combined with `--include`:

    .venv-linux/bin/python index.py ~/Zotero/zotero.sqlite --include titles notes --start-date 2025-01-01

- **Notes and annotations follow the item they belong to.** A highlight made today on a paper added in 2019 counts as 2019. A standalone note, or a PDF with no parent item, uses its own `Date Added`.
- Days are counted in your computer's local time.
- As with `--include`, the dates are not remembered, so give them every time. Entries outside the range are removed from the index, and widening the range later means embedding them again.

You can test a search right away, before setting up the chat model. Use the Python from your environment:

    .venv-linux/bin/python -c "from common import search; print(search('memory and sleep'))"


### 7. Tell llama-server about the tool

Create a file named `mcp-linux.json` or `mcp-windows.json` in this folder, using **full paths**.

Linux:

```json
{
  "mcpServers": {
    "zotero": {
      "command": "/path/to/zotero-notes-mcp/.venv-linux/bin/python",
      "args": ["/path/to/zotero-notes-mcp/server.py"]
    }
  }
}
```

Windows (forward slashes work and avoid escaping problems):

```json
{
  "mcpServers": {
    "zotero": {
      "command": "D:/zotero-notes-mcp/.venv-win/Scripts/python.exe",
      "args": ["D:/zotero-notes-mcp/server.py"]
    }
  }
}
```


### 8. Start your chat model

In a second terminal:

    llama-server.exe -m D:\path-to\your-chat-model.gguf --mcp-servers-config mcp-windows.json

Open the address it prints in your browser. The tool appears as `zotero_search_notes`. You do not start `server.py` yourself; `llama-server` does that.

Try: *"Search my Zotero notes for ideas about memory consolidation."*


MCP support in `llama-server` is experimental and lets it run the programs listed in the config file. Only list programs you trust, and do not expose the server to a network.


## Everyday use

1. Start the embedding server (step 4).
2. Start your chat model (step 8).
3. After adding or editing items, notes or annotations, close Zotero and run step 6 again, with the same [`--include`](#choose-what-to-index) and [date options](#limit-by-date-added) as before. Only new and changed entries are embedded, and deleted ones are removed.


## Reading the results

Results are grouped. Each one is a paper (or other item, or a standalone note), ranked by its best match. It shows:

- the item's `itemID` and `key`, the best similarity score, and a `zotero://` link that selects it in Zotero;
- up to three of its best matches, each marked `title`, `note` or `annotation`, with its score and the start of the text;
- for each annotation, a second link that opens the document at that annotation.

The result limit (8 by default) counts papers, not matches. For a standalone note, the link, `itemID` and `key` are the note's own. For a PDF with no parent item, they are the PDF's own. In annotations, `Highlight` is text from the document and `Comment` is what was written about it.

The search always returns the closest matches, even if none is truly relevant. Scores are best used to compare results within one search.

`itemID` belongs to one particular database. `key` stays the same across synced computers.


### Choose what to search

Say so in your request, for example *"Search only my notes and highlights for memory consolidation."* The chat model then sets the search tool's `types` option, using any combination of `titles` (which includes abstracts), `notes` and `annotations`. Otherwise it searches everything.

This only filters what is already in the index. What gets indexed is set with [`--include`](#choose-what-to-index).

To test a filtered search without the chat model:

    .venv-linux/bin/python -c "from common import search; print(search('memory and sleep', types=['titles', 'notes']))"


## Settings

These are set by default above, but for new indexes you can change them. (What to index is not set here: use [`--include`](#choose-what-to-index).)


| Setting | What it does | Default |
| --- | --- | --- |
| `NOTES_INDEX` | Where the index is saved. A full path, or a path relative to this folder | `notes_index.sqlite` |
| `EMBED_URL` | Address of the embedding server | `http://127.0.0.1:8081/v1/embeddings` |

These are environment variables. Set them in the terminal before running `index.py`:

    set NOTES_INDEX=D:/path-to/your-index/trial-index.sqlite		# Windows CMD
    
    $env:NOTES_INDEX = "D:/path-to/your-index/notes_index.sqlite"    # Windows PowerShell
    
    export NOTES_INDEX=/path/to/your-index/notes_index.sqlite    # Linux

Give the server the same values by adding them to your JSON file, next to `"args"`:

```json
"env": { "NOTES_INDEX": "D:/zotero-data/notes_index.sqlite" }
```

**Changing the model:** edit `MODEL_TAG` in `common.py` so that everything is re-embedded. The `QUERY_PREFIX` and `DOC_PREFIX` lines there are specific to EmbeddingGemma and may need changing too.


## Keeping files off your system drive (optional)

- Keep this folder, the model file and llama.cpp on your chosen drive.
- Load models with `-m` and a file path, as above, so nothing is downloaded to a cache.
- `--no-cache-dir` stops `pip` keeping downloads. It still uses temporary files during installation. On Windows you can redirect them first: `$env:TEMP = "D:\temp"; $env:TMP = "D:\temp"` (the folder must exist).
- If you install packages without a virtual environment, check where they went with `python -m pip show mcp numpy`.


## Dual boot (Windows and Linux)

Both systems can share the folder, model file and index on a common drive.

- Each system needs its own environment (step 3) and its own JSON file (step 7).
- To share a custom index location, set `NOTES_INDEX` on each system, using that system's path to the same file.
- Turn off **Fast Startup** in Windows, otherwise Linux may not be able to write safely to a shared NTFS drive.
- If each system has its own Zotero database, sync them before indexing. Indexing from an out-of-date database removes notes it does not contain.


## Troubleshooting

| Problem | What to check |
| --- | --- |
| `Connection refused` while indexing, or "Cannot reach the embedding server" | The server from step 4 is not running, or uses a different port |
| "No index at ..." | Run step 6, and check `NOTES_INDEX` matches in the terminal and JSON file |
| "The copy is damaged" or `database disk image is malformed` | Close Zotero and index again |
| `No module named 'mcp'` or `'numpy'` | Use the Python inside `.venv-win` or `.venv-linux`, both in commands and in the JSON file |
| The tool does not appear | Check the JSON file for typos and full paths, then restart the chat server and read its terminal output |
| Older or newer items are missing | Check the `--start-date` and `--end-date` you last used: they refer to `Date Added`, not publication date |
| `index.py` stops with `HTTP Error 500`, or the embedding server reports `device lost` | Restart the embedding server and run step 6 again with the same options. Finished entries are kept |
| A type is missing from results | Run `index.py` with that type in `--include`, or without the option, with Zotero closed |
| "The index is empty or from an earlier version" | Run step 6 |
| The model answers without searching | Ask it to "search my Zotero notes", and check that it supports tool calling |


## Privacy

`notes_index.sqlite` contains your titles, abstracts, notes and annotations (including highlighted passages), unencrypted. In group libraries, this includes other members' notes and annotations. During indexing a temporary copy of your whole database (`zotero_copy.sqlite`) is made in this folder and then deleted. If indexing is forcibly stopped, delete that copy yourself.

With a local chat model, nothing needs to leave your computer. If you connect this server to an online AI service, the matching text is sent to that service.

**Contributors:** never commit `.sqlite` files. The included `.gitignore` excludes them.


## Known limitations

- Image and drawing annotations are only indexed if they have a comment.
- Written with English notes in mind. Very long text is split into smaller parts before embedding, at a space where there is one.
- Tables, images and formatting are ignored; only the text is indexed.
- Other MCP clients that run local (stdio) servers should work, but none has been tested.


## Uninstall

Delete this folder and the model file, plus your index if you saved it elsewhere. Your Zotero library is unaffected.

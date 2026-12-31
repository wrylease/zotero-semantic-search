"""MCP server (stdio) with one tool. Never print to stdout here."""
from typing import Literal
from mcp.server import MCPServer
from common import TYPES, search

mcp = MCPServer("zotero-notes")

@mcp.tool()
def search_library(query: str, limit: int = 8, types: list[Literal[TYPES]] | None = None) -> str:
    """Search the user's Zotero library by meaning: titles with abstracts, notes, and PDF annotations.
    Each result is one paper (or standalone note) with its key, a link to select it, its relevance score
    and its best matches. Leave types empty to search everything. Set it only when the user asks for certain 
    types, and list all that apply: "titles" (also covers abstracts), "notes", "annotations" (highlights and comments).
    Format the select link, plus the "open annotation" link for any annotation you mention, as clickable links
    of the form zotero:// . In annotations, "Highlight" is text from the document and "Comment" is a reader's own remark."""
    try:
        return search(query, limit, types)
    except OSError:
        return "Cannot reach the embedding server. Start it on port 8081 and try again."

if __name__ == "__main__":
    mcp.run()

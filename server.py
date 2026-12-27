"""MCP server (stdio) with one tool. Never print to stdout here."""
from typing import Literal
from mcp.server import MCPServer
from common import search

mcp = MCPServer("zotero-notes")

@mcp.tool()
def search_notes(query: str, limit: int = 8,
                 kind: Literal["all", "notes", "annotations"] = "all") -> str:
    """Search the user's Zotero notes and PDF annotations (highlights and comments) by meaning.
    Returns matches marked as note or annotation, with the parent item's ID and key, and links.
    Set kind to "notes" or "annotations" only when the user asks for one type (highlights count as annotations).
    Annotations have two links (open the annotation, select the parent item): give the user both.
    In annotations, "Highlight" is text from the document and "Comment" is a reader's own remark."""
    try:
        return search(query, limit, kind)
    except OSError:
        return "Cannot reach the embedding server. Start it on port 8081 and try again."

if __name__ == "__main__":
    mcp.run()

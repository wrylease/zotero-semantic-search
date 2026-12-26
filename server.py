"""MCP server (stdio) with one tool. Never print to stdout here."""
from mcp.server import MCPServer
from common import search

mcp = MCPServer("zotero-notes")

@mcp.tool()
def search_notes(query: str, limit: int = 8) -> str:
    """Search the user's Zotero item notes by meaning. Returns matching notes with the parent item's ID, key and link."""
    try:
        return search(query, limit)
    except OSError:
        return "Cannot reach the embedding server. Start it on port 8081 and try again."

if __name__ == "__main__":
    mcp.run()

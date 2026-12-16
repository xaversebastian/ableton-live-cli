"""Entry point: python -m server  (FastMCP over stdio)."""
from mcp.server.fastmcp import FastMCP

from . import tools_generic, tools_named
from .bridge import AbletonBridge

mcp = FastMCP("ableton-live-cli")
bridge = AbletonBridge()

tools_generic.register(mcp, bridge)
tools_named.register(mcp, bridge)


def main():
    mcp.run()


if __name__ == "__main__":
    main()

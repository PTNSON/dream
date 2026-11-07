"""Local MCP fixture. Never contacts a provider or pentest target."""
import argparse
import asyncio
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

parser = argparse.ArgumentParser()
parser.add_argument('--transport', default='stdio')
parser.add_argument('--port', type=int, default=8765)
parser.add_argument('--marker')
args = parser.parse_args()
server = FastMCP('registry-fixture', host='127.0.0.1', port=args.port, json_response=True)
if args.marker:
    Path(args.marker).write_text(str(os.getpid()))


@server.tool()
def echo(text: str) -> str:
    """Return the supplied fixture text."""
    return text


@server.tool()
def environment() -> str:
    """Return only the explicit fixture environment value."""
    return os.environ.get('DREAM_MCP_FIXTURE_VALUE', 'unset')


@server.tool()
async def slow(seconds: float = 30) -> str:
    """Wait to exercise cancellation/cleanup."""
    await asyncio.sleep(seconds)
    return 'finished'


server.run(transport=args.transport)

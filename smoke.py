"""Run from a terminal inside T3 Code to check MCP and local database access."""
import asyncio
import sys
import os
from pathlib import Path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    params = StdioServerParameters(command=sys.executable,
        args=[str(Path(__file__).with_name("hive.py")), "serve"],
        env={k:v for k,v in os.environ.items() if k in ('T3CODE_THREAD_ID','T3CODE_HOME')})
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()
        for tool in (await client.list_tools()).tools:
            if tool.name in ("hive_share", "hive_claim"):
                continue  # It would tell real teammates something.
            result = await client.call_tool(tool.name, {"query":"Flopwire", "include_self":True}
                                            if tool.name == "hive_search" else {})
            assert not result.isError, result.content
            print(tool.name, "OK")


if __name__ == "__main__":
    asyncio.run(main())

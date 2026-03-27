"""Standalone TUI client — connects to a running PicoClaw gateway over WebSocket."""

import asyncio
import json
import sys
import itertools
from typing import AsyncIterator

import websockets
from rich.console import Console
from rich.live import Live
from rich.text import Text

DEFAULT_HOST = "localhost"
DEFAULT_PORT = 8765

console = Console()
_id_counter = itertools.count(1)


def _next_id() -> int:
    return next(_id_counter)


def _build_request(text: str, peer_id: str = "tui-user") -> str:
    return json.dumps({
        "jsonrpc": "2.0",
        "method": "chat",
        "params": {"text": text, "peer_id": peer_id, "channel": "tui"},
        "id": _next_id(),
    })


async def _receive_response(ws) -> str:
    raw = await ws.recv()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return f"[error] malformed response: {raw[:200]}"

    if "error" in data:
        err = data["error"]
        return f"[error {err.get('code')}] {err.get('message')}"

    return data.get("result") or ""


async def chat_loop(host: str, port: int) -> None:
    uri = f"ws://{host}:{port}"
    console.print(f"[dim]Connecting to {uri}...[/dim]")

    try:
        async with websockets.connect(uri) as ws:
            console.print(f"[green]Connected.[/green] Type [bold]/quit[/bold] to exit.\n")

            while True:
                try:
                    console.print("[cyan]You:[/cyan] ", end="")
                    text = await asyncio.get_event_loop().run_in_executor(None, input)
                except (EOFError, KeyboardInterrupt):
                    break

                text = text.strip()
                if not text:
                    continue
                if text.lower() in ("/quit", "/exit", "exit", "quit"):
                    break

                await ws.send(_build_request(text))

                # Show a spinner while waiting
                with Live(Text("⏳ thinking...", style="dim"), refresh_per_second=4, console=console):
                    response = await _receive_response(ws)

                console.print(f"[green]Assistant:[/green] {response}\n")

    except (ConnectionRefusedError, OSError):
        console.print(
            f"[red]Connection refused.[/red] Is the gateway running?\n"
            f"  Start with: [bold]make serve[/bold] (gateway only) or [bold]make start[/bold]"
        )
        sys.exit(1)
    except websockets.exceptions.WebSocketException as e:
        console.print(f"[red]WebSocket error:[/red] {e}")
        sys.exit(1)

    console.print("\n[dim]Bye![/dim]")


def main(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> None:
    import argparse

    parser = argparse.ArgumentParser(description="PicoClaw TUI — gateway client")
    parser.add_argument("--host", default=host, help=f"Gateway host (default: {host})")
    parser.add_argument("--port", type=int, default=port, help=f"Gateway port (default: {port})")
    args = parser.parse_args()

    asyncio.run(chat_loop(args.host, args.port))


if __name__ == "__main__":
    main()

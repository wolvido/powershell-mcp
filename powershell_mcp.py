"""Local stdio MCP server for PowerShell 7 on Windows."""

import asyncio
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from threading import Thread
from typing import Annotated, BinaryIO

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from powershell_files import edit_file, read_file, search_content
from powershell_terminal import Terminal

server = FastMCP("PowerShell")
server.add_tool(read_file)
server.add_tool(edit_file)
server.add_tool(search_content)
OUTPUT_LIMIT = 1024 * 1024


def capture(stream: BinaryIO, output: bytearray) -> None:
    # Drain both pipes even after the cap so the child can finish writing.
    with stream:
        while chunk := stream.read(65536):
            remaining = OUTPUT_LIMIT + 1 - len(output)
            if remaining > 0:
                output.extend(chunk[:remaining])


def resolve_shell(cwd):
    shell = os.getenv("POWERSHELL_MCP_EXE") or shutil.which("pwsh.exe")
    if not shell:
        raise RuntimeError("Install PowerShell 7 or set POWERSHELL_MCP_EXE")
    if cwd is not None and not Path(cwd).is_dir():
        raise ValueError(f"Invalid working directory: {cwd}")
    return shell


@server.tool()
async def run_powershell(
    command: Annotated[str, Field(min_length=1)],
    cwd: str | None = None,
    timeout_seconds: Annotated[int, Field(ge=1, le=3600)] = 60,
) -> dict:
    """Run a PowerShell script in a fresh local PowerShell 7 process.

    Use an absolute Windows cwd when the working directory matters. Commands
    have the server user's permissions. Return stdout, stderr, exit code,
    timeout status and truncation flags. No state persists across calls.
    """
    return await asyncio.to_thread(run_script, command, cwd, timeout_seconds)


def run_script(command, cwd, timeout_seconds):
    shell = resolve_shell(cwd)
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    with tempfile.TemporaryDirectory() as folder:
        script = Path(folder, "command.ps1")
        script.write_text(command, encoding="utf-8")
        environment = dict(os.environ, POWERSHELL_MCP_SCRIPT=str(script))
        wrapper = (
            "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
            "$ErrorActionPreference = 'Stop'; "
            "& $env:POWERSHELL_MCP_SCRIPT; "
            "if ($null -ne $LASTEXITCODE) { exit $LASTEXITCODE }"
        )
        with subprocess.Popen(
            [shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", wrapper],
            env=environment,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ) as process:
            readers = [
                Thread(target=capture, args=(getattr(process, name), buffer))
                for name, buffer in buffers.items()
            ]
            for reader in readers:
                reader.start()
            timed_out = False
            try:
                process.wait(timeout=timeout_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                subprocess.run(
                    ["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True,
                )
                process.kill()
                process.wait()
            for reader in readers:
                reader.join()

    result = {"exit_code": process.returncode, "timed_out": timed_out}
    for name, buffer in buffers.items():
        result[name] = buffer[:OUTPUT_LIMIT].decode("utf-8", errors="replace")
        result[name + "_truncated"] = len(buffer) > OUTPUT_LIMIT
    return result


sessions: dict[str, Terminal] = {}
Wait = Annotated[int, Field(ge=0, le=30000)]


def lookup(session_id):
    if session_id not in sessions:
        raise ValueError("Unknown or expired session ID")
    return sessions[session_id]


@server.tool()
async def start_powershell(
    command: str | None = None,
    cwd: str | None = None,
    timeout_seconds: Annotated[int, Field(ge=1, le=86400)] = 3600,
    wait_ms: Wait = 0,
) -> dict:
    """Start a background command or omit command for a persistent interactive shell.
    Use the returned session_id to poll, write input or stop. Timeout covers the
    whole session. Output includes terminal escapes and may echo input.
    """
    if len(sessions) >= 16:
        for key, session in sessions.items():
            if session.done:
                del sessions[key]
                break
        else:
            raise ValueError("Stop a running session first (16 active sessions)")
    terminal = Terminal(resolve_shell(cwd), command, cwd, timeout_seconds)
    sessions[terminal.id] = terminal
    return await terminal.read(wait_ms)


@server.tool()
async def poll_powershell(session_id: str, wait_ms: Wait = 1000) -> dict:
    """Consume new terminal output, waiting up to wait_ms for data or completion."""
    return await lookup(session_id).read(wait_ms)


@server.tool()
async def write_powershell(session_id: str, text: str, wait_ms: Wait = 250) -> dict:
    """Send literal input. Append a carriage return to submit a line. Return new output."""
    session = lookup(session_id)
    if session.done or session.reason:
        raise ValueError("Session ended. Poll for final output.")
    session.pty.write(text)
    return await session.read(wait_ms)


@server.tool()
async def stop_powershell(session_id: str) -> dict:
    """Stop this terminal and its children, returning final output and status."""
    session = lookup(session_id)
    session.stop("stopped")
    await asyncio.shield(session.task)
    return await session.read(0)



def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()

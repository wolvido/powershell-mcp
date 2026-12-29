"""Local stdio MCP server for PowerShell 7 on Windows."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from threading import Thread
from typing import Annotated, BinaryIO

from mcp.server.fastmcp import FastMCP
from pydantic import Field

server = FastMCP("PowerShell")
OUTPUT_LIMIT = 1024 * 1024


def capture(stream: BinaryIO, output: bytearray) -> None:
    # Drain both pipes even after the cap so the child can finish writing.
    with stream:
        while chunk := stream.read(65536):
            remaining = OUTPUT_LIMIT + 1 - len(output)
            if remaining > 0:
                output.extend(chunk[:remaining])


@server.tool()
def run_powershell(
    command: Annotated[str, Field(min_length=1)],
    cwd: str | None = None,
    timeout_seconds: Annotated[int, Field(ge=1, le=3600)] = 60,
) -> dict:
    """Run a PowerShell script in a fresh local PowerShell 7 process.

    Use an absolute Windows cwd when the working directory matters. Commands
    have the server user's permissions. Return stdout, stderr, exit code,
    timeout status and truncation flags. No state persists across calls.
    """
    shell = os.getenv("POWERSHELL_MCP_EXE") or shutil.which("pwsh.exe")
    if not shell:
        raise RuntimeError("Install PowerShell 7 or set POWERSHELL_MCP_EXE")
    if cwd is not None and not Path(cwd).is_dir():
        raise ValueError(f"Invalid working directory: {cwd}")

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


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()

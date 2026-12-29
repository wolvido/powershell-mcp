"""Windows terminal sessions owned by a single MCP connection."""

import asyncio
import os
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import win32api
import win32con
import win32job
from winpty import PTY

LIMIT = 1024 * 1024


def create_job():
    job = win32job.CreateJobObject(None, uuid4().hex)
    info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
    return job


class Terminal:
    def __init__(self, shell, command, cwd, timeout_seconds):
        self.id = uuid4().hex
        self.output = ""
        self.truncated = False
        self.done = False
        self.exit_code = None
        self.reason = None
        self.changed = asyncio.Event()
        self.job = create_job()
        self.pty = PTY(120, 30, backend=0)
        self.folder = tempfile.TemporaryDirectory()
        script = Path(self.folder.name, "job.ps1")
        # Block user code until Windows has assigned the shell to our job.
        gate = Path(self.folder.name, "ready")
        bootstrap = (
            "while (!(Test-Path -LiteralPath $env:MCP_READY)) { Start-Sleep -Milliseconds 20 }; "
        )
        args = ["-NoLogo", "-NoProfile"]
        if command is None:
            args.append("-NoExit")
            bootstrap += "Remove-Module PSReadLine -ErrorAction SilentlyContinue"
        else:
            script.write_text(command, encoding="utf-8")
            bootstrap += (
                "$ErrorActionPreference='Stop'; & $env:MCP_SCRIPT; "
                "if ($null -ne $LASTEXITCODE) { exit $LASTEXITCODE }"
            )
        args.extend(["-Command", bootstrap])
        env = dict(os.environ, MCP_READY=str(gate), MCP_SCRIPT=str(script))
        block = "\0".join(f"{key}={value}" for key, value in env.items()) + "\0\0"
        self.pty.spawn(shell, cmdline=" " + subprocess.list2cmdline(args),
                       cwd=cwd or os.getcwd(), env=block)
        handle = win32api.OpenProcess(
            win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, self.pty.pid
        )
        try:
            win32job.AssignProcessToJobObject(self.job, handle)
            gate.touch()
        except Exception:
            win32api.TerminateProcess(handle, 1)
            raise
        finally:
            handle.Close()
        self.deadline = time.monotonic() + timeout_seconds
        self.task = asyncio.create_task(self.monitor())

    def stop(self, reason):
        if not self.done and not self.reason and self.pty.isalive():
            win32job.TerminateJobObject(self.job, 1)
            self.reason = reason

    async def monitor(self):
        try:
            while True:
                if time.monotonic() >= self.deadline:
                    self.stop("timeout")
                alive = self.pty.isalive()
                chunk = self.pty.read()
                if chunk:
                    self.output += chunk
                    if len(self.output) > LIMIT:
                        self.output = self.output[-LIMIT:]
                        self.truncated = True
                    self.changed.set()
                elif not alive:
                    self.exit_code = self.pty.get_exitstatus()
                    break
                await asyncio.sleep(0 if chunk else 0.03)
        except Exception as error:
            self.reason = f"terminal error: {error}"
        finally:
            self.job.Close()
            self.pty = None
            self.done = True
            self.changed.set()
            self.folder.cleanup()

    async def read(self, wait_ms):
        if not self.done and not self.output and wait_ms:
            try:
                await asyncio.wait_for(self.changed.wait(), wait_ms / 1000)
            except TimeoutError:
                pass
        result = dict(session_id=self.id, output=self.output, truncated=self.truncated,
                      done=self.done, exit_code=self.exit_code, reason=self.reason)
        self.output = ""
        self.truncated = False
        self.changed.clear()
        return result

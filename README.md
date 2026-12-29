# PowerShell MCP

Run PowerShell 7 scripts on Windows from a local MCP client over stdio.
Each call starts a fresh, non-interactive process with profiles disabled.
The client can run arbitrary code with your Windows account’s permissions.
Connect only trusted clients.

## Install

Use Python 3.12 or later, Git and PowerShell 7. Run these commands in PowerShell.

~~~powershell
git clone https://github.com/wolvido/powershell-mcp.git
Set-Location powershell-mcp
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
~~~

## Connect

For Codex, register the installed launcher from the checkout.

~~~powershell
codex mcp add powershell --env "POWERSHELL_MCP_EXE=$((Get-Command pwsh.exe).Source)" -- (Resolve-Path .\.venv\Scripts\powershell-mcp.exe).Path
codex mcp get powershell
~~~

For other stdio clients, use the absolute path to the same executable as the
server command. The launcher finds pwsh.exe on PATH unless you set
POWERSHELL_MCP_EXE to its absolute path.

## Run a script

Ask your client to call `run_powershell` with these arguments.

~~~json
{
  "command": "$PSVersionTable.PSVersion.ToString()\nGet-Location",
  "cwd": "C:\\Windows",
  "timeout_seconds": 30
}
~~~

Only `command` is required. The directory defaults to the server’s working
directory. The timeout defaults to 60 seconds and accepts 1 to 3600 seconds.
The server attempts to stop the process tree on timeout.

The result includes `exit_code`, `timed_out`, `stdout` and `stderr`.
Each stream retains its first MiB of UTF-8 output. Check `stdout_truncated`
and `stderr_truncated` for clipping. PowerShell errors stop the script by
default. Use an explicit `exit` to override the last native exit code.
Use a single multiline command for steps that share variables or functions.

## Build a wheel

~~~powershell
.\.venv\Scripts\python.exe -m pip wheel --no-deps --wheel-dir dist .
~~~

Remove the Codex connection with `codex mcp remove powershell`.

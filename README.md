# PowerShell MCP

Run PowerShell 7 commands and interactive terminals on Windows from any
model connected to a local stdio MCP client. The client starts the server
and exposes its tools to the model. No model-specific SDK or API key is required.

**Access** · Tools execute arbitrary commands with the Windows permissions
of the server account. Connect only trusted clients. Terminal input can
appear in the transcript.

## Install

Use Windows 10 (1809 or newer) or Windows 11, Git, Python 3.12 and PowerShell 7.

~~~powershell
git clone https://github.com/wolvido/powershell-mcp.git
Set-Location powershell-mcp
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
(Resolve-Path .\.venv\Scripts\powershell-mcp.exe).Path
~~~

## Connect a client

Select local stdio transport and use the printed launcher path as the command
with no arguments. For clients using the common JSON format, replace the
example path with yours.

~~~json
{
  "mcpServers": {
    "powershell": {
      "command": "D:\\repo\\powershell-mcp\\.venv\\Scripts\\powershell-mcp.exe",
      "args": []
    }
  }
}
~~~

The server finds pwsh.exe on PATH. Set the server environment variable
POWERSHELL_MCP_EXE to an absolute executable path to select another installation.
Reload the connection. Ask the model to list tools and run
`$PSVersionTable.PSVersion.ToString()` with `run_powershell`.

## Choose a tool

| Tool | Use |
| --- | --- |
| `run_powershell` | Wait for a single script with separate stdout, stderr and exit code. |
| `start_powershell` | Start a terminal and return a session ID. Supply a script for a job or omit it for a persistent shell. |
| `poll_powershell` | Read new terminal output and check completion. |
| `write_powershell` | Send text or control characters to a running terminal. |
| `stop_powershell` | Terminate a session and its child processes. |

### One command

~~~json
{"command":"Get-Location","cwd":"C:\\Windows","timeout_seconds":30}
~~~

The default working directory is inherited from the server. One-shot calls
start a fresh process with profiles disabled and a 60-second default timeout
(1–3600 seconds). Each output stream retains its first MiB. Check
`stdout_truncated`, `stderr_truncated`, `timed_out` and `exit_code`.
PowerShell errors stop the script by default.

### Interactive example

Call each tool with the arguments below, substituting the returned session ID.

~~~text
start_powershell  {"cwd":"C:\\Windows"}
write_powershell  {"session_id":"ID","text":"$answer = 42\r"}
write_powershell  {"session_id":"ID","text":"Write-Output $answer\r"}
poll_powershell   {"session_id":"ID","wait_ms":2000}
write_powershell  {"session_id":"ID","text":"exit\r"}
~~~

Send a carriage return (\r) to submit a line or \u0003 for Ctrl+C.
Terminal output combines stdout and stderr and can include input echo and
ANSI control sequences. Reads consume new output. Poll until done is true.
Each terminal keeps the latest 1,048,576 unread characters and reports overflow
with `truncated`. The default lifetime is one hour (1–86400 seconds).
Each server holds 16 sessions, evicting completed sessions when full.
Sessions belong to one server process. Disconnecting ends its running jobs.

## Build a wheel

~~~powershell
.\.venv\Scripts\python.exe -m pip wheel --no-deps --wheel-dir dist .
~~~

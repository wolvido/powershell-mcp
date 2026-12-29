# PowerShell MCP

Read, search and edit files or run PowerShell 7 commands and interactive terminals on Windows from any
model connected to a local stdio MCP client. The client starts the server
and exposes its tools to the model. No model-specific SDK or API key is required.

**Access** Â· Tools execute arbitrary commands with the Windows permissions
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
| `read_file` | Read an inclusive range of lines, numbered from 1. |
| `search_content` | Find matching lines in a file or folder using a regular expression. |
| `edit_file` | Replace a unique block of text or explicitly replace all matches. |
| `run_powershell` | Wait for a single script with separate stdout, stderr and exit code. |
| `start_powershell` | Start a terminal and return a session ID. Supply a script for a job or omit it for a persistent shell. |
| `poll_powershell` | Read new terminal output and check completion. |
| `write_powershell` | Send text or control characters to a running terminal. |
| `stop_powershell` | Terminate a session and its child processes. |

### File operations

Use absolute paths. Each example shows one tool call.

~~~text
search_content  {"path":"D:/project","pattern":"^timeout =","glob":"*.py","context":1}
read_file       {"path":"D:/project/config.py","start_line":10,"end_line":18}
edit_file       {"path":"D:/project/config.py","old_text":"timeout = 30","new_text":"timeout = 60"}
~~~

These tools accept UTF-8 with or without a BOM and UTF-16 with a BOM, up to
8 MiB per file. Reads return up to 16,000 characters. Narrow the line range
when `truncated` is true.

Search uses case-insensitive Python regex by default. Set `case_sensitive`
to true for exact case. It returns up to 20 matching lines by default
(`max_results` up to 100), with 0–5 surrounding lines on each side.
Each line excerpt is limited to 500 characters. Paths and excerpts share a
16,000-character budget. Recursive scans skip .git, .venv, node_modules,
__pycache__, symbolic links and junctions. The `skipped` count covers files
that could not be read as supported text.

Edits require an existing file and a literal match. Multiple matches require
`replace_all: true` or a more specific selection. An empty `new_text` deletes
the matched text. The tool keeps the original encoding and accepts LF input
for CRLF files. It checks the original contents again before replacing the file.

### One command

~~~json
{"command":"Get-Location","cwd":"C:\\Windows","timeout_seconds":30}
~~~

The default working directory is inherited from the server. One-shot calls
start a fresh process with profiles disabled and a 60-second default timeout
(1â€“3600 seconds). Each output stream retains its first MiB. Check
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
with `truncated`. The default lifetime is one hour (1â€“86400 seconds).
Each server holds 16 sessions, evicting completed sessions when full.
Sessions belong to one server process. Disconnecting ends its running jobs.

## Build a wheel

~~~powershell
.\.venv\Scripts\python.exe -m pip wheel --no-deps --wheel-dir dist .
~~~

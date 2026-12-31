# mcp-leakcheck

Checks whether an MCP client leaves stdio server processes running after the client ends.

It starts your client with a bundled test server, waits for the client to end, allows a grace period
for cleanup, then lists any test server processes still alive. It needs Python 3 and `ps`
(macOS or Linux) and has no other dependencies. It has only been run on macOS so far.

## Usage

```bash
python3 mcp_leakcheck.py [--scenario NAME] [--client-timeout 60] [--grace 5] -- CLIENT [ARGS...]
```

The client must connect to the test server and, for `stuck` and `wrapper`, call its one tool,
`leakcheck_probe`. Give it the server in one of these ways:

| In the client command | Environment variable | Content |
|---|---|---|
| `{config}` | `MCP_LEAKCHECK_CONFIG` | path of an `mcpServers` JSON file |
| `{server}` | `MCP_LEAKCHECK_SERVER` | the server command (shell-quoted string / JSON list) |

A client still running at `--client-timeout` gets SIGTERM, then SIGKILL 10 seconds later.
Leaked test processes are always killed at the end.

### Claude Code

This makes one small model call per scenario and does not change your settings:

```bash
python3 mcp_leakcheck.py --client-timeout 25 --grace 10 -- \
  claude -p "Call the leakcheck_probe tool once, then reply done." --model haiku \
  --mcp-config {config} --strict-mcp-config --restricted --tools "" \
  --allowedTools mcp__leakcheck__leakcheck_probe --permission-prompts none \
  --no-session-persistence --max-budget-usd 0.10
```

### opencode

This uses a local stand-in model, so nothing is sent to a model provider, and a temporary config and
data folder. Start the model in one terminal:

```bash
python3 examples/stub_model.py 8765
```

Then in another:

```bash
python3 mcp_leakcheck.py --client-timeout 15 --grace 10 -- python3 examples/opencode_client.py 8765
```

### Cursor CLI

This uses your existing Cursor login and makes one real model call per scenario. Config and chats go to
a temporary folder, and shell, file and web fetch tools are denied. `cursor-agent` itself may download
`typescript-language-server` through `npx` if it is not cached yet.

```bash
python3 mcp_leakcheck.py --client-timeout 20 --grace 10 -- python3 examples/cursor_client.py auto
```

## Scenarios

| Name | Test server behaviour | What a client needs to do |
|---|---|---|
| `polite` | exits when stdin closes | close stdin or signal it |
| `stuck` | hangs inside the tool call, so it does not notice stdin closing | send a signal |
| `sigterm` | ignores closed stdin, SIGINT and SIGTERM | use SIGKILL in the end |
| `wrapper` | a launcher that does not pass on signals, with a `stuck` server as its child | stop the whole process tree or group |

## Results and exit codes

Output is JSON with one verdict per scenario.

| Exit code | Meaning |
|---|---|
| 0 | every scenario was `clean` |
| 1 | at least one `leak` |
| 2 | no leak, but at least one `inconclusive` (also used for bad arguments) |

A run is `inconclusive` when the client could not be started, never reached the scenario, had to be
killed with SIGKILL, or still has a running process that owns the server (for example, a launcher that
ended before the real client). Other client processes left behind are listed in `client_left`; they do
not change the verdict, and they are killed at the end too.

`client_end` says how the client ended: `exited` by itself, `terminated` (SIGTERM at the timeout) or
`killed`. `client_output_tail` can contain private text from the client, so read it before sharing.

## Real clients tested

31 December 2026, macOS 27.3.1, Python 3.15.2, 10 second grace period.

| Client | `polite` | `stuck` | `sigterm` | `wrapper` |
|---|---|---|---|---|
| Claude Code 2.1.352 (`claude -p`, Haiku) | clean 2/2 | clean 3/3 | clean 2/2 | **leak 5/5** |
| opencode 2.5.1 (`run --standalone`, stand-in model) | clean 3/3 | clean 3/3 | **leak 3/3** | clean 3/3 |
| Cursor CLI 2026.12.29 (`cursor-agent -p`, Auto model) | clean 3/3 | clean 2/2 | clean 3/3 | **leak 2/2** |

- **Claude Code, `wrapper`:** its debug log shows it signalling the process it started and then
  recording a clean exit, while the wrapper's child was still alive. This happened both when Claude
  Code was stopped with SIGTERM (3 runs) and when the tool call timed out and it exited by itself
  (2 runs, `MCP_TOOL_TIMEOUT=3000`).
- **opencode, `sigterm`:** it exited normally with code 0 and the server was still alive 10 seconds
  later.
- **Cursor CLI, `wrapper`:** the wrapper was gone but its child was still alive 10 seconds after
  SIGTERM. An earlier third run showed the same, but the checker then called it inconclusive because of
  the helper below; that rule has since been fixed.
- **Cursor CLI helper:** in every run its own `worker-server` and a TypeScript language server were
  still running when `cursor-agent` ended, and in the `wrapper` runs they were still there 10 seconds
  later. They are not MCP servers, so they are not counted as leaks.
- In the `stuck` runs, and in the `wrapper` runs unless noted, the client was stopped with SIGTERM.
- Left out: one Claude Code `sigterm` run made before the test server ignored SIGINT, and one batch of
  opencode runs made on an overloaded machine, where the prompt was sent before the test server had
  connected.

Not tested: interactive sessions, Ctrl-C or closing the terminal, opencode's shared background service
(it outlives the command by design), Linux, the Cursor desktop app, and every other MCP client.

## Limits

- A leak here means "alive after the grace period". A server that would stop later still counts, so
  confirm a leak with a longer `--grace`.
- `sigterm` and `wrapper` are deliberately harsh. A leak there does not mean ordinary servers leak.
- Only the bundled test server's own processes are checked, not your real MCP servers.
- A client process that moves to its own process group (a daemon) is not noticed. If it still owns the
  server, that is reported as a leak.
- Processes are matched by pid and start time (to the second) right before being killed.
- If the checker itself is killed with SIGKILL, test servers stop by themselves after the client
  timeout plus grace plus 60 seconds.
- Heavy load can delay a client's connection and make runs inconclusive or misleading. Run few at once.

## Tests

```bash
python3 -m unittest discover -s tests
```

These use simulated clients and take about a minute.

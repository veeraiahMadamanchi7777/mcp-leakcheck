#!/usr/bin/env python3
"""Run `opencode run` against the leakcheck server and the local stub model.

Usage: mcp_leakcheck.py -- python3 examples/opencode_client.py [STUB_PORT]
Config, data and cache go to the run's temporary folder, so your own opencode setup is untouched.
exec keeps the pid, so mcp_leakcheck watches opencode itself."""
import json, os, sys

port = sys.argv[1] if len(sys.argv) > 1 else "8765"
home = os.path.join(os.path.dirname(os.environ["MCP_LEAKCHECK_CONFIG"]), "opencode")
work = os.path.join(home, "work")
os.makedirs(work)
os.chdir(work)
config = {
    "mcp": {"servers": {"leakcheck": {"type": "local",
                                      "command": json.loads(os.environ["MCP_LEAKCHECK_SERVER"]),
                                      "codemode": False}}},  # offer the probe as a direct tool
    "provider": {"stub": {"npm": "@ai-sdk/openai-compatible", "name": "stub",
                          "options": {"baseURL": f"http://127.0.0.1:{port}/v1", "apiKey": "none"},
                          "models": {"stub": {"name": "stub", "tool_call": True}}}},
    "model": "stub/stub",
}
env = {**os.environ, "OPENCODE_CONFIG_CONTENT": json.dumps(config),
       "OPENCODE_DISABLE_AUTOUPDATE": "1", "OPENCODE_DISABLE_MODELS_FETCH": "1",
       "OPENCODE_DISABLE_CLAUDE_CODE": "1"}
for kind in ("CONFIG", "DATA", "STATE", "CACHE"):
    env[f"XDG_{kind}_HOME"] = os.path.join(home, kind.lower())
# --standalone: a private server, not the shared background service, which outlives the command by design.
# --auto is safe here: the stub model never asks for any tool except the probe.
os.execvpe("opencode", ["opencode", "run", "--standalone", "--auto", "--print-logs", "--log-level", "info",
                        "--model", "stub/stub", "Call the leakcheck_probe tool once."], env)

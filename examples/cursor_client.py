#!/usr/bin/env python3
"""Run `cursor-agent -p` against the leakcheck server. Needs an existing Cursor login.

Usage: mcp_leakcheck.py -- python3 examples/cursor_client.py [MODEL]
Makes a real model call. Config, chats and approvals go to the run's temporary folder.
exec keeps the pid, so mcp_leakcheck watches cursor-agent itself."""
import json, os, shutil, sys

home = os.path.join(os.path.dirname(os.environ["MCP_LEAKCHECK_CONFIG"]), "cursor")
work = os.path.join(home, "work")
os.makedirs(os.path.join(work, ".cursor"))
shutil.copy(os.environ["MCP_LEAKCHECK_CONFIG"], os.path.join(work, ".cursor", "mcp.json"))
with open(os.path.join(work, ".cursor", "cli.json"), "w") as f:
    json.dump({"permissions": {"allow": ["Mcp(leakcheck:leakcheck_probe)"],
                               "deny": ["Shell(*)", "Read(**)", "Write(**)", "WebFetch(*)"]}}, f)
os.chdir(work)
env = {**os.environ, "CURSOR_CONFIG_DIR": os.path.join(home, "config"),
       "CURSOR_DATA_DIR": os.path.join(home, "data")}
os.execvpe("cursor-agent", ["cursor-agent", "-p", "--output-format", "stream-json", "--trust", "--approve-mcps",
                            "--model", sys.argv[1] if len(sys.argv) > 1 else "auto", "--workspace", work,
                            "Call the leakcheck_probe tool once, then reply done. Use no other tool."], env)

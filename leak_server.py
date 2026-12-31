"""Minimal stdio MCP server that misbehaves on shutdown in a chosen way."""
import argparse, json, os, signal, subprocess, sys, threading, time

PROTOCOL = "2025-06-18"
PS = "/bin/ps" if os.path.exists("/bin/ps") else "ps"  # clients may pass a minimal PATH


def identity(pid):
    """Process start time, so a recycled pid is never mistaken for ours.

    ps prints local time, and the client may give the server another TZ, so pin it."""
    out = subprocess.run([PS, "-o", "lstart=", "-p", str(pid)], capture_output=True,
                         text=True, env={**os.environ, "LC_ALL": "C", "TZ": "UTC"})
    return " ".join(out.stdout.split())


def record(state, role):
    started = identity(os.getpid())
    if not started:
        sys.exit("leakcheck: ps gave no start time, so this server could not be tracked")
    path = os.path.join(state, f"proc-{role}-{os.getpid()}.json")
    with open(path + ".tmp", "w") as f:
        json.dump({"role": role, "pid": os.getpid(), "started": started}, f)
    os.replace(path + ".tmp", path)


def reached(state):
    open(os.path.join(state, "reached"), "w").close()


def linger():
    while True:  # ended by the max-life timer if nobody kills us
        time.sleep(60)


def reply(msg_id, result=None, error=None):
    body = {"jsonrpc": "2.0", "id": msg_id}
    body.update({"error": error} if error else {"result": result})
    sys.stdout.write(json.dumps(body) + "\n")
    sys.stdout.flush()


def serve(scenario, state):
    if scenario == "sigterm":
        # Some clients try SIGINT first; ignore both so only SIGKILL works.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    record(state, "server")
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        method, msg_id = msg.get("method"), msg.get("id")
        if msg_id is None:
            continue
        if method == "initialize":
            version = msg.get("params", {}).get("protocolVersion", PROTOCOL)
            reply(msg_id, {"protocolVersion": version, "capabilities": {"tools": {}},
                           "serverInfo": {"name": "leakcheck", "version": "0.1.0"}})
            if scenario in ("polite", "sigterm"):
                reached(state)
        elif method == "tools/list":
            reply(msg_id, {"tools": [{"name": "leakcheck_probe",
                                      "description": "Test tool. Call it once with no arguments.",
                                      "inputSchema": {"type": "object", "properties": {}}}]})
        elif method == "tools/call":
            if scenario in ("stuck", "wrapper"):
                reached(state)
                linger()  # never answers, never sees stdin close
            reply(msg_id, {"content": [{"type": "text", "text": "ok"}]})
        elif method == "ping":
            reply(msg_id, {})
        else:
            reply(msg_id, error={"code": -32601, "message": "Method not found"})
    if scenario == "sigterm":
        linger()  # ignores stdin close as well


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--scenario", required=True)
    p.add_argument("--state", required=True)
    p.add_argument("--max-life", type=float, default=120)
    p.add_argument("--inner", action="store_true")
    a = p.parse_args()
    # Do not inherit ignored signals (shells do that for "&" jobs). Default SIGINT also stops
    # Python from killing the wrapper's child for us.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    # Last resort if the checker itself dies: no test server outlives max-life.
    timer = threading.Timer(a.max_life, os._exit, (0,))
    timer.daemon = True
    timer.start()
    if a.scenario == "wrapper" and not a.inner:
        # Like a launcher that does not forward signals to its child.
        record(a.state, "wrapper")
        sys.exit(subprocess.call([sys.executable, os.path.abspath(__file__), *sys.argv[1:], "--inner"]))
    serve(a.scenario, a.state)


if __name__ == "__main__":
    main()

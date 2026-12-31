#!/usr/bin/env python3
"""Check whether an MCP client leaves stdio server processes behind."""
import argparse, glob, json, os, shlex, signal, subprocess, sys, tempfile, time

from leak_server import PS, identity

SCENARIOS = ("polite", "stuck", "sigterm", "wrapper")
SERVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "leak_server.py")


def alive(proc):
    out = subprocess.run([PS, "-o", "stat=", "-p", str(proc["pid"])], capture_output=True, text=True)
    stat = out.stdout.strip()
    return bool(stat) and not stat.startswith("Z") and identity(proc["pid"]) == proc["started"]


def recorded(state):
    procs = []
    for path in sorted(glob.glob(os.path.join(state, "proc-*.json"))):
        with open(path) as f:
            procs.append(json.load(f))
    return procs


def group_members(pgid):
    """Live processes in the client's process group, with start times."""
    out = subprocess.run([PS, "-axo", "pid=,pgid=,stat="], capture_output=True, text=True).stdout
    rows = [line.split() for line in out.splitlines()]
    pids = [int(r[0]) for r in rows if len(r) == 3 and int(r[1]) == pgid and not r[2].startswith("Z")]
    return [p for p in ({"pid": pid, "started": identity(pid)} for pid in pids) if p["started"]]


def has_ancestor(pid, candidates):
    """Is this process a descendant of one of the candidate pids?"""
    out = subprocess.run([PS, "-axo", "pid=,ppid="], capture_output=True, text=True).stdout
    parent = dict(tuple(map(int, line.split())) for line in out.splitlines())
    while pid > 1 and pid in parent:
        pid = parent[pid]
        if pid in candidates:
            return True
    return False


def kill(procs):
    for p in procs:
        if alive(p):  # re-checked right before the signal, by pid and start time
            try:
                os.kill(p["pid"], signal.SIGKILL)
            except ProcessLookupError:
                pass


def wait_client(client, timeout):
    try:
        return "exited", client.wait(timeout)
    except subprocess.TimeoutExpired:
        client.terminate()
    try:
        return "terminated", client.wait(10)
    except subprocess.TimeoutExpired:
        client.kill()
        return "killed", client.wait()


def observe(argv, env, state, log, timeout, grace):
    """Run the client, then report which servers and client processes outlive the grace period."""
    client = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL, stdout=log,
                              stderr=subprocess.STDOUT, start_new_session=True)
    group = []
    try:
        end, code = wait_client(client, timeout)
        group = group_members(client.pid)
        # Clients may still be cleaning up, so poll before calling it a leak.
        deadline = time.time() + grace
        while True:
            servers = [p for p in recorded(state) if alive(p)]
            if not servers or time.time() >= deadline:
                break
            time.sleep(0.1)
        ours = {p["pid"] for p in recorded(state)}
        client_left = [p["pid"] for p in group if p["pid"] not in ours and alive(p)]
        return {"client_end": end, "client_code": code, "client_left": client_left,
                "still_owned": any(has_ancestor(p["pid"], client_left) for p in servers),
                "leaked": [{"role": p["role"], "pid": p["pid"]} for p in servers]}
    finally:  # also on Ctrl-C
        if client.poll() is None:  # not reaped yet, so its group id is still ours
            os.killpg(client.pid, signal.SIGKILL)
            client.wait()
        kill(group + recorded(state))


def judge(r, was_reached, grace):
    if not was_reached:
        return "inconclusive", "client never reached the scenario"
    if r["client_end"] == "killed":
        return "inconclusive", "client had to be force-killed, so it could not clean up"
    how = "exited" if r["client_end"] == "exited" else "was stopped with SIGTERM at the timeout"
    if not r["leaked"]:
        return "clean", f"no server processes left after the client {how}"
    if r["still_owned"]:  # e.g. a launcher ended before the real client
        return "inconclusive", "a client process is still running and still owns the server"
    return "leak", f"still running {grace:g}s after the client {how}"


def check(scenario, command, client_timeout=60, grace=5):
    with tempfile.TemporaryDirectory(prefix="mcp-leakcheck-") as state:
        server = [sys.executable, SERVER, "--scenario", scenario, "--state", state,
                  "--max-life", str(client_timeout + grace + 60)]
        config = os.path.join(state, "mcp.json")
        with open(config, "w") as f:
            json.dump({"mcpServers": {"leakcheck": {"command": server[0], "args": server[1:]}}}, f)
        argv = [a.replace("{config}", config).replace("{server}", shlex.join(server)) for a in command]
        env = {**os.environ, "MCP_LEAKCHECK_CONFIG": config, "MCP_LEAKCHECK_SERVER": json.dumps(server)}
        log_path = os.path.join(state, "client.log")
        result = {"scenario": scenario, "verdict": "inconclusive", "reason": "", "leaked": []}
        with open(log_path, "wb") as log:
            try:
                result.update(observe(argv, env, state, log, client_timeout, grace))
            except OSError as e:
                return {**result, "reason": f"could not start client: {e}"}
        was_reached = os.path.exists(os.path.join(state, "reached"))
        result["verdict"], result["reason"] = judge(result, was_reached, grace)
        if result["verdict"] != "clean":
            with open(log_path, errors="replace") as f:
                result["client_output_tail"] = f.read()[-1000:]
        return result


def interrupted(signum, frame):
    raise KeyboardInterrupt


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, usage="%(prog)s [options] -- CLIENT [ARGS...]")
    p.add_argument("--scenario", choices=SCENARIOS, action="append", help="repeatable; default: all")
    p.add_argument("--client-timeout", type=float, default=60)
    p.add_argument("--grace", type=float, default=5, help="seconds allowed for cleanup")
    p.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    command = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not command:
        p.error("give the client command after --")
    if not identity(os.getpid()):
        p.error("ps does not work here, so processes cannot be tracked")
    signal.signal(signal.SIGTERM, interrupted)  # clean up on SIGTERM as on Ctrl-C
    results = [check(s, command, a.client_timeout, a.grace) for s in a.scenario or SCENARIOS]
    print(json.dumps({"results": results}, indent=2))
    verdicts = {r["verdict"] for r in results}
    return 1 if "leak" in verdicts else 2 if "inconclusive" in verdicts else 0


if __name__ == "__main__":
    sys.exit(main())

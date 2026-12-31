"""Tiny MCP client. Styles: good, naive, term, int, slow, none, frozen, tz (naive, server gets
another TZ), launcher (parent dies on SIGTERM while the real client keeps running)."""
import json, os, signal, subprocess, sys, time

style = sys.argv[1]
if style == "none":
    sys.exit(0)
if style == "launcher":
    sys.exit(subprocess.call([sys.executable, os.path.abspath(__file__), "hang"]))
if style == "frozen":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
p = subprocess.Popen(json.loads(os.environ["MCP_LEAKCHECK_SERVER"]), stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, text=True, start_new_session=True,
                     env={**os.environ, "TZ": "Asia/Tokyo"} if style == "tz" else None)

def send(**m):
    p.stdin.write(json.dumps({"jsonrpc": "2.0", **m}) + "\n")
    p.stdin.flush()

send(id=1, method="initialize", params={"protocolVersion": "2025-06-18", "capabilities": {},
                                        "clientInfo": {"name": "t", "version": "0"}})
p.stdout.readline()
send(method="notifications/initialized")
send(id=2, method="tools/call", params={"name": "leakcheck_probe", "arguments": {}})
time.sleep(0.5)
if style in ("frozen", "hang"):
    time.sleep(60)
elif style == "term":
    p.stdin.close()
    p.terminate()
elif style == "int":
    p.stdin.close()
    p.send_signal(signal.SIGINT)
    time.sleep(1)
elif style == "good":
    p.stdin.close()
    try:
        p.wait(0.5)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
elif style == "helper":  # exits, but leaves an unrelated helper of its own running
    subprocess.Popen(["sleep", "30"])
elif style == "slow":  # cleanup finishes shortly after the client itself exits
    subprocess.Popen(["sh", "-c", f"sleep 1; kill -9 -{p.pid}"], start_new_session=True)

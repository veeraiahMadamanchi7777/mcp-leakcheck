#!/usr/bin/env python3
"""Local OpenAI-compatible stand-in model: calls leakcheck_probe once, then says "done".

Lets a real client be tested without a paid or remote model. Usage: stub_model.py [PORT]"""
import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def next_message(req):
    names = [t.get("function", {}).get("name", "") for t in req.get("tools") or []]
    probe = next((n for n in names if n.endswith("leakcheck_probe")), None)
    if probe and not any(m.get("role") == "tool" for m in req.get("messages", [])):
        return {"role": "assistant", "content": None, "tool_calls": [{
            "index": 0, "id": "call_1", "type": "function",
            "function": {"name": probe, "arguments": "{}"}}]}, "tool_calls"
    return {"role": "assistant", "content": "done"}, "stop"


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        message, finish = next_message(req)
        print("tools:", [t.get("function", {}).get("name") for t in req.get("tools") or []], "->", finish, file=sys.stderr, flush=True)
        base = {"id": "stub", "created": 0, "model": "stub"}
        usage = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
        if req.get("stream"):
            chunks = [{**base, "object": "chat.completion.chunk",
                       "choices": [{"index": 0, "delta": d, "finish_reason": f}], **extra}
                      for d, f, extra in ((message, None, {}), ({}, finish, {"usage": usage}))]
            body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
            kind = "text/event-stream"
        else:
            body = json.dumps({**base, "object": "chat.completion", "usage": usage,
                               "choices": [{"index": 0, "message": message, "finish_reason": finish}]})
            kind = "application/json"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()

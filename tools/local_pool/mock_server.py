#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自测用的假 ollama：只为验证 worker 的协议与队列逻辑，不参与生产。

    python mock_server.py --port 18434 --tok-per-sec 8
"""

import argparse
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class H(BaseHTTPRequestHandler):
    tok_per_sec = 8.0

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.endswith("/models"):
            self._json({"object": "list", "data": [
                {"id": "local-3b", "object": "model"},
                {"id": "local-q8", "object": "model"},
            ]})
        else:
            self._json({"ok": True})

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        msgs = req.get("messages", [])
        p = sum(len(m.get("content", "")) for m in msgs)
        out = f"[mock] 收到 {len(msgs)} 条消息，{p} 字；模型 {req.get('model')}"
        time.sleep(min(1.5, len(out) / max(self.tok_per_sec, 0.1) * 4 / 4))
        self._json({
            "id": "mock-1",
            "object": "chat.completion",
            "model": req.get("model"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": out},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": p, "completion_tokens": len(out), "total_tokens": p + len(out)},
        })


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18434)
    a = ap.parse_args()
    print(f"mock ollama on http://127.0.0.1:{a.port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()

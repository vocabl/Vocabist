"""Local stand-in for NVIDIA's OpenAI-compatible chat endpoint, for CI end-to-end tests ONLY.

It lets the real API, AI Gateway and app exercise the "NVIDIA configured" paths (AI Coach,
editorial pre-review) on a runner without network access to NVIDIA or a real key. It is never
part of the product: the API reaches it only when a test sets NVIDIA_API_BASE_URL to
http://127.0.0.1:9911/v1. Answers are fixed and obviously test data.

    python nvidia_stub.py            # listens on 127.0.0.1:9911
"""
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer

CALLS = []


def answer(messages):
    text = " ".join(str(m.get("content", "")) for m in messages)
    if "careful editor" in text:
        m = re.search(r"Checks to report \(use exactly these codes\): (\{.*?\})\n", text)
        codes = list(json.loads(m.group(1))) if m else []
        return {"overall": "pass", "checks": [{"code": c, "status": "pass", "note": "e2e stub"} for c in codes],
                "issues": [], "suggestions": [{"field": "usage_notes", "suggested": "E2E stub suggestion: check this usage note.",
                                               "reason": "test data"}],
                "confidence": 0.8, "uncertainties": [], "human_verification_important": True}
    return {"explanation": "E2E stub explanation: this word appears in your lesson.",
            "example": "E2E stub example sentence.", "mnemonic": "E2E stub memory hook."}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        auth = self.headers.get("Authorization", "")
        CALLS.append({"path": self.path, "model": body.get("model"), "has_auth": auth.startswith("Bearer ")})
        if not self.path.endswith("/chat/completions") or not auth.startswith("Bearer "):
            self.send_response(404 if auth else 401)
            self.end_headers()
            return
        out = {"choices": [{"message": {"content": json.dumps(answer(body.get("messages") or []))},
                            "finish_reason": "stop"}], "usage": {"total_tokens": 42}}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        data = json.dumps({"calls": len(CALLS), "authenticated": all(c["has_auth"] for c in CALLS)}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 9911), H).serve_forever()

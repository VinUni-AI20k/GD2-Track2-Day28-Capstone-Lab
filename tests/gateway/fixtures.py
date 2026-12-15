"""Offline upstream doubles. Only loaded by the isolated lab Compose project."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import time

TRACE = Path("/tmp/otlp-received")

TOOLS = {
    "mcp-data": ["describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage"],
    "mcp-knowledge": ["search_documents", "get_document"],
    "mcp-actions": ["create_credit_request"],
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, value, status=200):
        data = json.dumps(value).encode() if value is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(None, 405)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/api/public/otel/v1/traces" and raw:
            TRACE.touch()
            self.send_response(200)
            self.send_header("Content-Type", "application/x-protobuf")
            self.end_headers()
            return
        body = json.loads(raw)
        usage = {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15}
        if self.path == "/v1/chat/completions":
            msg = {"role": "assistant", "content": "Xin chào từ gateway lab"}
            if body.get("tools"):
                msg["tool_calls"] = [{"id": "call_lab", "type": "function", "function": {
                    "name": body["tools"][0]["function"]["name"], "arguments": "{}"}}]
            return self.reply({"id": "chatcmpl-lab", "object": "chat.completion", "created": 1700000000,
                               "model": body["model"], "usage": usage,
                               "choices": [{"index": 0, "message": msg,
                                            "finish_reason": "tool_calls" if "tool_calls" in msg else "stop"}]})
        if self.path == "/v1/embeddings":
            return self.reply({"object": "list", "model": body["model"], "usage": usage, "data": [
                {"index": i, "object": "embedding", "embedding": [0.125] * 384}
                for i, _ in enumerate(body["input"])]})
        if self.path != "/mcp":
            return self.reply(None, 404)
        server = self.headers["Host"].split(":")[0]
        if self.headers.get("Authorization") != "Bearer lab-" + server:
            return self.reply({"error": "missing lab identity"}, 401)
        method = body["method"]
        if "id" not in body:
            return self.reply(None, 202)
        if method == "initialize":
            result = {"protocolVersion": body["params"]["protocolVersion"],
                      "capabilities": {"tools": {}}, "serverInfo": {"name": server, "version": "1"}}
        elif method == "tools/list":
            result = {"tools": [{"name": name, "description": name, "inputSchema": {"type": "object",
                                "properties": {}}} for name in TOOLS[server]]}
        elif method == "tools/call" and body["params"]["name"] == "describe_dataset":
            result = {"content": [{"type": "text", "text": "dataset-lab"}]}
        else:
            return self.reply(None, 405)
        self.reply({"jsonrpc": "2.0", "id": body["id"], "result": result})


if __name__ == "__main__":
    if sys.argv[1:] == ["reset"]:
        TRACE.unlink(missing_ok=True)
        sys.exit(0)
    if sys.argv[1:] == ["check"]:
        for _ in range(20):
            if TRACE.exists():
                print("OK OTLP received by simulated Langfuse endpoint")
                sys.exit(0)
            time.sleep(1)
        sys.exit("No OTLP export received")
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()

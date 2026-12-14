import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from agent.llm import local as local_llm


def fake_server(owned_by="llamacpp", models=("qwen-q4_0.gguf",)):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"object": "list", "data": [{"id": m, "object": "model", "owned_by": owned_by} for m in models]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def test_configured_llamacpp_wins():
    srv = fake_server()
    try:
        cfg = {"llamacpp": {"url": f"http://127.0.0.1:{srv.server_port}", "autodetect": False}, "strata": {}}
        f = local_llm.find(cfg, fresh=True)
        assert f["kind"] == "llamacpp" and f["label"] == "qwen-q4_0.gguf"
    finally:
        srv.shutdown()


def test_autodetect_needs_llamacpp_signature(monkeypatch):
    srv = fake_server(owned_by="someone-else")
    good = fake_server()
    try:
        monkeypatch.setattr(local_llm, "PORTS", [srv.server_port, good.server_port])
        f = local_llm.find({"llamacpp": {"autodetect": True}, "strata": {}}, fresh=True)
        assert f["url"].endswith(str(good.server_port))  # other OpenAI-style servers on a port aren't mistaken for it
    finally:
        srv.shutdown(); good.shutdown()


def test_basalt_only_config_never_scans(monkeypatch):
    good = fake_server()
    try:
        monkeypatch.setattr(local_llm, "PORTS", [good.server_port])
        assert local_llm.find({"basalt": {"url": "http://127.0.0.1:1"}}, fresh=True) is None  # no [llamacpp]: no port scan
    finally:
        good.shutdown()


def test_falls_back_to_strata_then_none(monkeypatch):
    monkeypatch.setattr(local_llm, "PORTS", [])
    st = fake_server(owned_by="strata")
    try:
        f = local_llm.find({"llamacpp": {}, "strata": {"url": f"http://127.0.0.1:{st.server_port}"}}, fresh=True)
        assert f["kind"] == "strata"
    finally:
        st.shutdown()
    empty = fake_server(models=())
    try:
        assert local_llm.find({"llamacpp": {}, "strata": {"url": f"http://127.0.0.1:{empty.server_port}"}}, fresh=True) is None
    finally:
        empty.shutdown()

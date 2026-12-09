"""Exercise gateway attribution on a child conversation's LLM call."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from openhands.sdk import LLM, Message, TextContent
from openhands.sdk.llm.call_context import LLMCallContext


@pytest.fixture
def gateway():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            model = body["model"]
            headers = {key.lower(): value for key, value in self.headers.items()}
            requests.append((self.path, model, headers))
            response = {
                "id": f"fixture-{model}",
                "object": "chat.completion",
                "created": 1,
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "Done."},
                    }
                ],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
            }
            payload = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("enabled", [False, True])
def test_gateway_attribution_reserved_profile_headers(gateway, monkeypatch, enabled):
    base, requests = gateway
    endpoint = f"{base}/v1"
    setting = {endpoint: ["ticket"]} if enabled else {}
    monkeypatch.setenv("OH_LLM_GATEWAY_ATTRIBUTION", json.dumps(setting))
    llm = LLM(
        model="openai/echo",
        api_key="fixture",
        base_url=endpoint,
        extra_headers={
            "X-OpenHands-Root-Session-ID": "manual-root",
            "X-OpenHands-Tag-Ticket": "MANUAL-8",
            "X-OpenHands-Tag-Private": "manual-only",
            "X-Fixture-Profile": "echo",
        },
    )
    root_id = "parent-session"
    context = LLMCallContext(tags=(("ticket", "DEMO-42"),)).for_conversation(root_id)
    child = context.for_conversation("child-session")
    llm.completion(
        messages=[Message(role="user", content=[TextContent(text="Run the fixture.")])],
        call_context=child,
    )

    [(_, _, headers)] = requests
    assert headers["x-fixture-profile"] == "echo"
    assert headers["authorization"] == "Bearer fixture"
    assert headers["x-litellm-session-id"] == "child-session"
    assert headers["x-openhands-root-session-id"] == (
        root_id if enabled else "manual-root"
    )
    assert headers["x-openhands-tag-ticket"] == ("DEMO-42" if enabled else "MANUAL-8")
    assert headers.get("x-openhands-tag-private") == (
        None if enabled else "manual-only"
    )

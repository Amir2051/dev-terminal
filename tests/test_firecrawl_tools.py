from __future__ import annotations

import asyncio
import json

from app import firecrawl_tools, main


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.is_success = 200 <= status_code < 300

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("fake HTTP error")


class FakeAsyncClient:
    last_url = None
    last_headers = None
    last_json = None
    response_payload = {"success": True, "data": [{"title": "Example", "url": "https://example.com", "description": "Public page"}]}

    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, **kwargs):
        type(self).last_url = url
        type(self).last_headers = kwargs.get("headers")
        type(self).last_json = kwargs.get("json")
        return FakeResponse(type(self).response_payload)


def test_search_uses_v2_api_and_bounds_results(monkeypatch):
    monkeypatch.setattr(firecrawl_tools.httpx, "AsyncClient", FakeAsyncClient)
    result = asyncio.run(firecrawl_tools.execute("firecrawl_search", {"query": "safe web research", "limit": 1}, "fc-test-key"))
    payload = json.loads(result)
    assert FakeAsyncClient.last_url == "https://api.firecrawl.dev/v2/search"
    assert FakeAsyncClient.last_headers["Authorization"] == "Bearer fc-test-key"
    assert FakeAsyncClient.last_json == {"query": "safe web research", "limit": 1}
    assert payload["provider"] == "firecrawl"
    assert payload["result_count"] == 1


def test_scrape_blocks_local_hosts_before_network(monkeypatch):
    monkeypatch.setattr(firecrawl_tools.httpx, "AsyncClient", FakeAsyncClient)
    before = FakeAsyncClient.last_url
    result = asyncio.run(firecrawl_tools.execute("firecrawl_scrape", {"url": "https://127.0.0.1/admin"}, "fc-test-key"))
    assert "rejected" in result.lower()
    assert FakeAsyncClient.last_url == before


def test_scrape_extracts_bounded_markdown(monkeypatch):
    monkeypatch.setattr(firecrawl_tools.httpx, "AsyncClient", FakeAsyncClient)
    FakeAsyncClient.response_payload = {"success": True, "data": {"markdown": "Hello public web", "metadata": {"title": "Example", "sourceURL": "https://example.com", "statusCode": 200}}}
    result = asyncio.run(firecrawl_tools.execute("firecrawl_scrape", {"url": "https://example.com"}, "fc-test-key"))
    payload = json.loads(result)
    assert FakeAsyncClient.last_url == "https://api.firecrawl.dev/v2/scrape"
    assert payload["markdown"] == "Hello public web"
    assert payload["title"] == "Example"


def test_agent_tool_specs_expose_firecrawl_without_project():
    names = {item["function"]["name"] for item in firecrawl_tools.tool_schemas()}
    assert names == {"firecrawl_search", "firecrawl_scrape"}


def test_chat_exposes_firecrawl_tools_without_a_selected_repository(monkeypatch):
    from fastapi.testclient import TestClient

    seen = {}

    class ToolSchemaClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, **kwargs):
            seen["names"] = [item["function"]["name"] for item in kwargs["json"].get("tools", [])]
            return FakeResponse({"message": {"role": "assistant", "content": "I can search and scrape public web pages."}})

    async def no_mcp_tools():
        # Simulate a connected GitHub MCP server: a Firecrawl-only request should
        # exclude unrelated remote schemas to keep local-model tool selection fast.
        return ([{"type": "function", "function": {
            "name": "mcp__github__search_code", "description": "Search code",
            "parameters": {"type": "object", "properties": {}}
        }}], [{"name": "github", "status": "connected", "tools": "1"}])

    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "discover_mcp_tools", no_mcp_tools)
    monkeypatch.setattr(main.httpx, "AsyncClient", ToolSchemaClient)
    response = TestClient(main.app, base_url="http://localhost").post(
        "/api/ai/chat", json={"prompt": "Research this on the web with Firecrawl"}
    )
    assert response.status_code == 200
    assert set(seen["names"]) == {"firecrawl_search", "firecrawl_scrape"}


def test_explicit_firecrawl_search_runs_tool_then_compact_llm_summary(monkeypatch):
    from fastapi.testclient import TestClient

    seen = {"tool_calls": [], "model_payloads": []}

    async def no_mcp_tools():
        return ([{"type": "function", "function": {"name": "mcp__github__search_code",
                "description": "Search code", "parameters": {"type": "object", "properties": {}}}}],
                [{"name": "github", "status": "connected", "tools": "1"}])

    async def fake_execute(name, arguments, project):
        seen["tool_calls"].append((name, arguments, project))
        return json.dumps({"provider": "firecrawl", "results": [
            {"title": "Official docs", "url": "https://docs.firecrawl.dev/api-reference/v2-introduction"}
        ]})

    class SummaryClient:
        def __init__(self, *args, **kwargs):
            pass
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            return False
        async def post(self, url, **kwargs):
            seen["model_payloads"].append(kwargs["json"])
            return FakeResponse({"message": {"role": "assistant", "content": "The official Firecrawl API v2 docs are at https://docs.firecrawl.dev/api-reference/v2-introduction."}})

    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "discover_mcp_tools", no_mcp_tools)
    monkeypatch.setattr(main, "_execute_agent_tool", fake_execute)
    monkeypatch.setattr(main.httpx, "AsyncClient", SummaryClient)
    response = TestClient(main.app, base_url="http://localhost").post("/api/ai/chat", json={
        "prompt": "Use Firecrawl to search the public web for official Firecrawl API v2 documentation. Call firecrawl_search, then summarize and include the source URL."
    })
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["tools_used"][0]["tool"] == "firecrawl_search"
    assert seen["tool_calls"][0][0] == "firecrawl_search"
    assert seen["tool_calls"][0][1]["query"] == "official Firecrawl API v2 documentation"
    assert "docs.firecrawl.dev" in payload["answer"]
    assert seen["model_payloads"][0]["tools"] is None
    assert seen["model_payloads"][0]["model"] == "qwen3:1.7b"
    assert payload["model"] == "qwen3:1.7b"
    assert seen["model_payloads"][0]["options"]["num_predict"] == 160

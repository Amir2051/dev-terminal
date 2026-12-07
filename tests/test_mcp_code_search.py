import asyncio
import base64
import json

from app import mcp_tools


def test_github_code_search_fallback_scans_bounded_repository_blobs(monkeypatch):
    content = b"from fastapi import FastAPI\napp = FastAPI()\n"
    secret_content = b"TOKEN=should-never-be-read"
    tree = {
        "truncated": False,
        "tree": [
            {"type": "blob", "path": "app/main.py", "sha": "blob-main", "size": len(content)},
            {"type": "blob", "path": ".env", "sha": "blob-env", "size": len(secret_content)},
        ],
    }
    calls = []

    class FakeResponse:
        def __init__(self, payload, status_code=200):
            self._payload = payload
            self.status_code = status_code

        def json(self):
            return self._payload

    class FakeAsyncClient:
        def __init__(self, **kwargs):
            assert kwargs["follow_redirects"] is False
            assert kwargs["headers"]["Authorization"] == "Bearer fake-token"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url):
            calls.append(url)
            if url == "https://api.github.com/repos/owner/private-repo":
                return FakeResponse({"default_branch": "main"})
            if url == "https://api.github.com/repos/owner/private-repo/git/trees/main?recursive=1":
                return FakeResponse(tree)
            if url.endswith("/git/blobs/blob-main"):
                return FakeResponse({"encoding": "base64", "content": base64.b64encode(content).decode()})
            if url.endswith("/git/blobs/blob-env"):
                raise AssertionError("secret files must not be fetched")
            raise AssertionError(f"unexpected URL: {url}")

    monkeypatch.setattr(mcp_tools.httpx, "AsyncClient", FakeAsyncClient)
    result = asyncio.run(mcp_tools._github_code_search_fallback("FastAPI repo:owner/private-repo", "fake-token"))
    payload = json.loads(result)
    assert payload["source"] == "bounded GitHub repository tree/blob fallback"
    assert payload["total_count"] == 1
    assert payload["items"][0]["path"] == "app/main.py"
    assert payload["items"][0]["matches"][0]["line"] == 1
    assert all(".env" not in url for url in calls)
    assert "should-never-be-read" not in result


def test_github_code_search_fallback_requires_explicit_repo_qualifier():
    result = asyncio.run(mcp_tools._github_code_search_fallback("FastAPI", "fake-token"))
    assert result is None

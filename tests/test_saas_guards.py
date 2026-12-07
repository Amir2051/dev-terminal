import asyncio
from collections import deque

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import main


def test_saas_mode_disables_host_local_features(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"testserver"})
    client = TestClient(main.app, base_url="https://testserver")

    response = client.get("/api/projects")

    assert response.status_code == 501
    assert "disabled in SaaS mode" in response.json()["detail"]


def test_saas_identity_requires_bearer_token(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"testserver"})
    client = TestClient(main.app, base_url="https://testserver")

    response = client.get("/api/me")

    assert response.status_code == 401
    assert "Bearer access token required" in response.json()["detail"]


def test_saas_requires_https_for_nonlocal_hosts(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"dev-terminal.example.com"})
    client = TestClient(main.app)

    response = client.get("/", headers={"host": "dev-terminal.example.com"})

    assert response.status_code == 400
    assert "HTTPS is required" in response.text


def test_local_mode_guard_rejects_saas_execution(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "saas")

    with pytest.raises(HTTPException) as exc:
        main._require_local_mode()

    assert exc.value.status_code == 501


def test_saas_responses_include_security_headers_and_are_not_cached(monkeypatch):
    monkeypatch.setattr(main, "_shared_pairing_limiter_reachable", lambda: asyncio.sleep(0, result=True))
    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"testserver"})
    monkeypatch.setattr(main, "SUPABASE_URL", "https://project.example.supabase.co")
    client = TestClient(main.app, base_url="https://testserver")

    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
    assert response.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert "https://project.example.supabase.co" in response.headers["content-security-policy"]
    assert "http://project.example.supabase.co" not in response.headers["content-security-policy"]


def test_health_separates_rate_limit_configuration_from_live_reachability(monkeypatch):
    async def unreachable():
        return False

    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"testserver"})
    monkeypatch.setattr(main, "PAIRING_RATE_LIMIT_REST_URL", "https://redis.example")
    monkeypatch.setattr(main, "PAIRING_RATE_LIMIT_REST_TOKEN", "test-token")
    monkeypatch.setattr(main, "_shared_pairing_limiter_reachable", unreachable)
    client = TestClient(main.app, base_url="https://testserver")

    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["pairing_rate_limit_configured"] is True
    assert response.json()["pairing_rate_limit_shared"] is False


def test_saas_csp_allows_http_only_for_loopback_supabase(monkeypatch):
    monkeypatch.setattr(main, "_shared_pairing_limiter_reachable", lambda: asyncio.sleep(0, result=False))
    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"testserver"})
    monkeypatch.setattr(main, "SUPABASE_URL", "http://127.0.0.1:55321")
    client = TestClient(main.app, base_url="https://testserver")

    response = client.get("/api/health")

    policy = response.headers["content-security-policy"]
    assert response.status_code == 200
    assert "http://127.0.0.1" in policy
    assert "ws://127.0.0.1" in policy


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("GET", "/api/repos", None),
        ("GET", "/api/projects", None),
        ("GET", "/api/tools", None),
        ("POST", "/api/tools/queue", {"tool_id": "pwd"}),
        ("GET", "/api/terminal/next-command", None),
    ],
)
def test_saas_mode_disables_every_host_execution_route(monkeypatch, method, path, payload):
    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"testserver"})
    client = TestClient(main.app, base_url="https://testserver")

    response = client.request(method, path, json=payload)

    assert response.status_code == 501
    assert "disabled in SaaS mode" in response.json()["detail"]


def test_saas_mode_rejects_unapproved_browser_origins(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"testserver"})
    monkeypatch.setattr(main, "APP_ORIGINS", {"https://app.example.com"})
    client = TestClient(main.app, base_url="https://testserver")

    response = client.get("/api/health", headers={"origin": "https://evil.example"})

    assert response.status_code == 403
    assert response.text == "Unexpected Origin"


def test_saas_mode_rejects_unknown_hosts(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"app.example.com"})
    client = TestClient(main.app, base_url="https://unknown.example.com")

    response = client.get("/api/health")

    assert response.status_code == 403
    assert response.text == "Unexpected Host header"


def test_tool_queue_stores_structured_tool_id_not_shell_command(monkeypatch, tmp_path):
    project = tmp_path / "safe-project"
    (project / ".git").mkdir(parents=True)
    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(main, "_command_queue", deque(maxlen=20))
    client = TestClient(main.app, base_url="http://localhost")

    response = client.post("/api/tools/queue", json={"tool_id": "git-status", "project": "safe-project"})

    assert response.status_code == 200
    queued = main._command_queue[-1]
    assert queued["tool_id"] == "git-status"
    assert queued["project"] == "safe-project"
    assert queued["event_id"]
    assert queued["command_preview"] == "git status --short --branch"
    assert "command" not in queued
    assert "cd --" not in str(main._command_queue[-1])


def test_pytest_preview_matches_the_interpreter_the_shell_will_use(tmp_path):
    assert main._tool_command_preview("pytest", tmp_path) == "python3 -m pytest -q"

    venv_python = tmp_path / "venv" / "bin" / "python"
    venv_python.parent.mkdir(parents=True)
    venv_python.write_text("#!/bin/sh\\nexit 0\\n")
    venv_python.chmod(0o755)
    assert main._tool_command_preview("pytest", tmp_path) == "venv/bin/python -m pytest -q"

    project_python = tmp_path / ".venv" / "bin" / "python"
    project_python.parent.mkdir(parents=True)
    project_python.write_text("#!/bin/sh\\nexit 0\\n")
    project_python.chmod(0o755)
    assert main._tool_command_preview("pytest", tmp_path) == ".venv/bin/python -m pytest -q"


def test_tool_catalog_exposes_safe_git_inspection_actions(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "local")
    client = TestClient(main.app, base_url="http://localhost")

    response = client.get("/api/tools")

    assert response.status_code == 200
    tools = {item["id"]: item for item in response.json()["tools"]}
    expected = {"git-diff-check", "git-changed-files", "git-untracked", "git-branches", "git-head-summary"}
    assert expected <= tools.keys()
    assert all(tools[tool_id]["needs_project"] is True for tool_id in expected)
    assert all(tools[tool_id]["write"] is False for tool_id in expected)
    assert all(tools[tool_id]["category"] == "Git" for tool_id in expected)


def test_pytest_queue_rejects_repository_without_test_files(monkeypatch, tmp_path):
    project = tmp_path / "no-tests"
    (project / ".git").mkdir(parents=True)
    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(main, "_command_queue", deque(maxlen=20))
    client = TestClient(main.app, base_url="http://localhost")

    response = client.post("/api/tools/queue", json={"tool_id": "pytest", "project": "no-tests"})

    assert response.status_code == 400
    assert "No Python pytest test files" in response.json()["detail"]
    assert not main._command_queue


def test_pytest_queue_accepts_repository_with_test_files(monkeypatch, tmp_path):
    project = tmp_path / "with-tests"
    (project / ".git").mkdir(parents=True)
    (project / "tests").mkdir()
    (project / "tests" / "test_example.py").write_text("def test_ok(): pass\n")
    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(main, "_command_queue", deque(maxlen=20))
    client = TestClient(main.app, base_url="http://localhost")

    response = client.post("/api/tools/queue", json={"tool_id": "pytest", "project": "with-tests"})

    assert response.status_code == 200
    assert main._command_queue[-1]["project"] == "with-tests"


def test_write_tool_still_requires_confirmation(monkeypatch, tmp_path):
    project = tmp_path / "safe-project"
    (project / ".git").mkdir(parents=True)
    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(main, "_command_queue", deque(maxlen=20))
    client = TestClient(main.app, base_url="http://localhost")

    response = client.post("/api/tools/queue", json={"tool_id": "git-pull", "project": "safe-project"})

    assert response.status_code == 400
    assert not main._command_queue


def test_shell_poll_returns_structured_tool_and_requires_token(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "TERMINAL_QUEUE_TOKEN", "test-queue-token")
    monkeypatch.setattr(main, "_command_queue", deque([{"tool_id": "pwd", "project": None}], maxlen=20))
    client = TestClient(main.app, base_url="http://localhost")

    denied = client.get("/api/terminal/next-command")
    allowed = client.get(
        "/api/terminal/next-command",
        headers={"X-Terminal-Queue-Token": "test-queue-token"},
    )

    assert denied.status_code == 403
    assert allowed.status_code == 200
    assert allowed.json() == {"tool": {"tool_id": "pwd", "project": None}}


def test_shell_hook_never_evaluates_http_response():
    from pathlib import Path

    shell_hook = (Path(__file__).resolve().parents[1] / "scripts" / "terminal-shell.sh").read_text()
    assert "eval \"$command\"" not in shell_hook
    assert "case \"$tool_id\" in" in shell_hook
    assert "Unknown tool ID" in shell_hook


def test_project_path_rejects_symlink_and_path_traversal(monkeypatch, tmp_path):
    from fastapi import HTTPException

    projects = tmp_path / "projects"
    projects.mkdir()
    outside = tmp_path / "outside"
    (outside / ".git").mkdir(parents=True)
    (projects / "real-project" / ".git").mkdir(parents=True)
    (projects / ".pyenv" / ".git").mkdir(parents=True)
    (projects / "linked-project").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(main, "PROJECTS_DIR", projects)

    with pytest.raises(HTTPException) as traversal:
        main._project_path("../outside")
    with pytest.raises(HTTPException) as symlink:
        main._project_path("linked-project")
    with pytest.raises(HTTPException) as hidden:
        main._project_path(".pyenv")

    assert traversal.value.status_code == 400
    assert symlink.value.status_code == 400
    assert hidden.value.status_code == 400
    assert main._project_path("real-project") == projects / "real-project"


def test_project_listing_excludes_hidden_git_directories(monkeypatch, tmp_path):
    projects = tmp_path / "projects"
    (projects / "real-project" / ".git").mkdir(parents=True)
    (projects / ".pyenv" / ".git").mkdir(parents=True)
    monkeypatch.setattr(main, "PROJECTS_DIR", projects)

    names = {item["name"] for item in main._list_projects()}

    assert "real-project" in names
    assert ".pyenv" not in names


def test_workspace_routes_require_authentication(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"testserver"})
    client = TestClient(main.app, base_url="https://testserver")

    listed = client.get("/api/workspaces")
    created = client.post("/api/workspaces", json={"name": "My workspace"})

    assert listed.status_code == 401
    assert created.status_code == 401


def test_list_workspaces_uses_verified_user_token_and_rls_scoped_request(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"testserver"})
    monkeypatch.setattr(main, "verify_access_token", lambda token: {"sub": "user-123", "role": "authenticated"})
    calls = {}

    async def fake_request(token, method, resource, **kwargs):
        calls.update(token=token, method=method, resource=resource, kwargs=kwargs)
        return [{"id": "workspace-1", "name": "Personal"}]

    monkeypatch.setattr(main, "_supabase_user_request", fake_request)
    client = TestClient(main.app, base_url="https://testserver")

    response = client.get("/api/workspaces", headers={"Authorization": "Bearer verified-token"})

    assert response.status_code == 200
    assert response.json()["workspaces"][0]["id"] == "workspace-1"
    assert calls["token"] == "verified-token"
    assert calls["method"] == "GET"
    assert calls["resource"] == "workspaces"
    assert calls["kwargs"]["params"]["select"] == "id,name,owner_id,workspace_type,created_at,updated_at"


def test_create_workspace_uses_verified_subject_and_not_client_owner_id(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"testserver"})
    monkeypatch.setattr(main, "verify_access_token", lambda token: {"sub": "trusted-user", "role": "authenticated"})
    calls = {}

    async def fake_request(token, method, resource, **kwargs):
        calls.update(token=token, method=method, resource=resource, kwargs=kwargs)
        return [{
            "id": "workspace-1",
            "name": "Safe workspace",
            "owner_id": "trusted-user",
            "workspace_type": "hybrid",
        }]

    monkeypatch.setattr(main, "_supabase_user_request", fake_request)
    client = TestClient(main.app, base_url="https://testserver")

    response = client.post(
        "/api/workspaces",
        headers={"Authorization": "Bearer verified-token"},
        json={"name": "  Safe workspace  ", "owner_id": "attacker-user"},
    )

    assert response.status_code == 201
    assert response.json()["workspace"]["owner_id"] == "trusted-user"
    assert calls["method"] == "POST"
    assert calls["resource"] == "workspaces"
    assert calls["kwargs"]["payload"] == {"name": "Safe workspace", "owner_id": "trusted-user"}
    assert calls["kwargs"]["prefer"] == "return=representation"


def test_create_workspace_rejects_blank_name(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"testserver"})
    monkeypatch.setattr(main, "verify_access_token", lambda token: {"sub": "trusted-user", "role": "authenticated"})
    client = TestClient(main.app, base_url="https://testserver")

    response = client.post(
        "/api/workspaces",
        headers={"Authorization": "Bearer verified-token"},
        json={"name": "   "},
    )

    assert response.status_code == 422


def test_supabase_workspace_proxy_forwards_user_jwt_and_anon_key_only(monkeypatch):
    monkeypatch.setattr(main, "SUPABASE_URL", "https://project.example")
    monkeypatch.setattr(main, "SUPABASE_ANON_KEY", "public-anon-test-key")
    calls = {}

    class FakeResponse:
        status_code = 200
        content = b'[{"id":"workspace-1"}]'

        @staticmethod
        def json():
            return [{"id": "workspace-1"}]

    class FakeClient:
        def __init__(self, timeout):
            calls["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def request(self, method, url, **kwargs):
            calls.update(method=method, url=url, kwargs=kwargs)
            return FakeResponse()

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeClient)

    import asyncio
    result = asyncio.run(
        main._supabase_user_request(
            "verified-user-jwt",
            "GET",
            "workspaces",
            params={"select": "id,name"},
        )
    )

    assert result == [{"id": "workspace-1"}]
    assert calls["url"] == "https://project.example/rest/v1/workspaces"
    assert calls["kwargs"]["headers"]["Authorization"] == "Bearer verified-user-jwt"
    assert calls["kwargs"]["headers"]["apikey"] == "public-anon-test-key"
    assert "service_role" not in str(calls["kwargs"]["headers"]).lower()


def test_supabase_workspace_proxy_rejects_rls_denial_without_leaking_response(monkeypatch):
    monkeypatch.setattr(main, "SUPABASE_URL", "https://project.example")
    monkeypatch.setattr(main, "SUPABASE_ANON_KEY", "public-anon-test-key")

    class FakeResponse:
        status_code = 403
        content = b'{"message":"private database detail"}'

    class FakeClient:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def request(self, *args, **kwargs):
            return FakeResponse()

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeClient)

    import asyncio
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main._supabase_user_request("verified-user-jwt", "GET", "workspaces"))

    assert exc.value.status_code == 403
    assert "private database detail" not in exc.value.detail


def test_workspace_routes_are_hidden_in_local_mode(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "local")
    client = TestClient(main.app, base_url="http://localhost")

    assert client.get("/api/workspaces", headers={"Authorization": "Bearer token"}).status_code == 404
    assert client.post(
        "/api/workspaces",
        headers={"Authorization": "Bearer token"},
        json={"name": "Local"},
    ).status_code == 404


def test_invalid_workspace_token_never_reaches_supabase(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "saas")
    monkeypatch.setattr(main, "ALLOWED_HOSTS", {"testserver"})

    def reject_token(_token):
        raise HTTPException(status_code=401, detail="Invalid access token.")

    def unexpected_request(*_args, **_kwargs):
        pytest.fail("Supabase must not be called for an invalid token")

    monkeypatch.setattr(main, "verify_access_token", reject_token)
    monkeypatch.setattr(main, "_supabase_user_request", unexpected_request)
    client = TestClient(main.app, base_url="https://testserver")

    response = client.get("/api/workspaces", headers={"Authorization": "Bearer invalid"})

    assert response.status_code == 401


def test_supabase_workspace_proxy_fails_closed_when_not_configured(monkeypatch):
    monkeypatch.setattr(main, "SUPABASE_URL", "")
    monkeypatch.setattr(main, "SUPABASE_ANON_KEY", "")

    import asyncio
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main._supabase_user_request("token", "GET", "workspaces"))

    assert exc.value.status_code == 503


def test_supabase_workspace_proxy_hides_upstream_transport_errors(monkeypatch):
    monkeypatch.setattr(main, "SUPABASE_URL", "https://project.example")
    monkeypatch.setattr(main, "SUPABASE_ANON_KEY", "public-anon-test-key")

    class BrokenClient:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def request(self, *args, **kwargs):
            raise main.httpx.ConnectError("sensitive upstream detail")

    monkeypatch.setattr(main.httpx, "AsyncClient", BrokenClient)

    import asyncio
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main._supabase_user_request("token", "GET", "workspaces"))

    assert exc.value.status_code == 502
    assert "sensitive upstream detail" not in exc.value.detail


def test_workspace_audit_migration_uses_minimal_trusted_trigger_writes():
    from pathlib import Path

    migration = Path(__file__).parents[1] / "supabase/migrations/20261014172000_workspace_audit_triggers.sql"
    sql = migration.read_text()

    assert "security definer" in sql.lower()
    assert "set search_path = ''" in sql.lower()
    assert "after insert or update on public.workspaces" in sql.lower()
    assert "'workspace.created'" in sql
    assert "'workspace.updated'" in sql
    assert "revoke all on function private.audit_workspace_changes() from public, anon, authenticated" in sql.lower()
    assert "new.name is distinct from old.name" in sql.lower()
    assert "workspace_audit_events" in sql


def test_workspace_select_policy_allows_owner_to_read_new_workspace_before_membership_trigger():
    from pathlib import Path

    migration = Path(__file__).parents[1] / "supabase/migrations/20261014174500_allow_owner_to_read_new_workspace.sql"
    sql = migration.read_text().lower()

    assert 'drop policy if exists "workspaces_select_member" on public.workspaces' in sql
    assert 'for select to authenticated' in sql
    assert 'owner_id = (select auth.uid()) or private.is_workspace_member(id)' in sql
    assert 'with check' not in sql
    assert 'service_role' not in sql


def test_terminal_activity_tracks_queue_start_and_completion(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "TERMINAL_QUEUE_TOKEN", "test-terminal-token")
    monkeypatch.setattr(main, "_command_queue", deque(maxlen=20))
    monkeypatch.setattr(main, "_activity_events", deque(maxlen=100))
    client = TestClient(main.app, base_url="http://localhost")

    queued = client.post("/api/tools/queue", json={"tool_id": "pwd"})
    assert queued.status_code == 200
    event_id = queued.json()["event_id"]
    assert client.get("/api/activity").json()["events"][0]["phase"] == "queued"

    headers = {"X-Terminal-Queue-Token": "test-terminal-token"}
    running = client.post("/api/terminal/activity", headers=headers,
                          json={"event_id": event_id, "phase": "running"})
    assert running.status_code == 200
    completed = client.post("/api/terminal/activity", headers=headers,
                            json={"event_id": event_id, "phase": "completed", "exit_code": 0})
    assert completed.status_code == 200
    event = client.get("/api/activity").json()["events"][0]
    assert event["phase"] == "completed"
    assert event["exit_code"] == 0


def test_terminal_activity_rejects_bad_token_and_unknown_event(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "TERMINAL_QUEUE_TOKEN", "test-terminal-token")
    monkeypatch.setattr(main, "_activity_events", deque(maxlen=100))
    client = TestClient(main.app, base_url="http://localhost")
    payload = {"event_id": "event-id-long-enough", "phase": "running"}
    denied = client.post("/api/terminal/activity", headers={"X-Terminal-Queue-Token": "wrong"}, json=payload)
    assert denied.status_code == 403
    missing = client.post("/api/terminal/activity", headers={"X-Terminal-Queue-Token": "test-terminal-token"}, json=payload)
    assert missing.status_code == 404


def test_github_repo_creation_requires_explicit_confirmation(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "GITHUB_TOKEN", "test-token")
    client = TestClient(main.app, base_url="http://localhost")
    response = client.post("/api/repos/create", json={"name": "rz-test-repo", "confirmed": False})
    assert response.status_code == 400
    assert "Explicit confirmation" in response.json()["detail"]


def test_github_repo_creation_rejects_invalid_names(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "local")
    client = TestClient(main.app, base_url="http://localhost")
    response = client.post("/api/repos/create", json={"name": "../unsafe", "confirmed": True})
    assert response.status_code == 422


def test_new_file_proposal_rejects_path_traversal_before_model_call(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "_project_path", lambda name: tmp_path)
    client = TestClient(main.app, base_url="http://localhost")
    response = client.post("/api/ai/propose-create-file", json={"project": "fixture", "path": "../outside.py", "instructions": "write code"})
    assert response.status_code == 400


def test_new_file_proposal_cannot_overwrite_existing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "_project_path", lambda name: tmp_path)
    (tmp_path / "existing.py").write_text("print('safe')\n")
    client = TestClient(main.app, base_url="http://localhost")
    response = client.post("/api/ai/propose-create-file", json={"project": "fixture", "path": "existing.py", "instructions": "replace it"})
    assert response.status_code == 409
    assert (tmp_path / "existing.py").read_text() == "print('safe')\n"


def test_github_clone_requires_explicit_confirmation(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "local")
    client = TestClient(main.app, base_url="http://localhost")
    response = client.post("/api/repos/clone", json={"full_name": "owner/repo", "target_name": "repo", "confirmed": False})
    assert response.status_code == 400
    assert "Explicit confirmation" in response.json()["detail"]


def test_github_clone_rejects_path_like_names(monkeypatch):
    monkeypatch.setattr(main, "APP_MODE", "local")
    client = TestClient(main.app, base_url="http://localhost")
    response = client.post("/api/repos/clone", json={"full_name": "owner/repo", "target_name": "../unsafe", "confirmed": True})
    assert response.status_code == 422


def test_new_file_proposal_requires_approval_then_creates_only_new_file(monkeypatch, tmp_path):
    import json

    class FakeResponse:
        status_code = 200
        def raise_for_status(self):
            return None
        def json(self):
            return {"message": {"content": json.dumps({"new_content": "print('hello')"})}}

    class FakeClient:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def post(self, *args, **kwargs): return FakeResponse()

    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "_project_path", lambda name: tmp_path)
    monkeypatch.setattr(main.httpx, "AsyncClient", FakeClient)
    (tmp_path / "src").mkdir()
    client = TestClient(main.app, base_url="http://localhost")
    proposed = client.post("/api/ai/propose-create-file", json={"project": "fixture", "path": "src/new.py", "instructions": "print hello"})
    assert proposed.status_code == 200, proposed.text
    assert not (tmp_path / "src/new.py").exists()
    proposal_id = proposed.json()["proposal_id"]
    denied = client.post("/api/ai/apply-create-file", json={"proposal_id": proposal_id, "confirmed": False})
    assert denied.status_code == 400
    applied = client.post("/api/ai/apply-create-file", json={"proposal_id": proposal_id, "confirmed": True})
    assert applied.status_code == 200, applied.text
    assert (tmp_path / "src/new.py").read_text() == "print('hello')"


def test_github_clone_uses_argument_vector_and_approved_target(monkeypatch, tmp_path):
    import subprocess

    captured = {}
    def fake_run(args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        target = Path(args[-1])
        target.mkdir()
        (target / ".git").mkdir()
        return subprocess.CompletedProcess(args, 0, "", "")

    from pathlib import Path
    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "PROJECTS_DIR", tmp_path)
    monkeypatch.setattr(main, "GITHUB_TOKEN", "")
    monkeypatch.setattr(main.subprocess, "run", fake_run)
    client = TestClient(main.app, base_url="http://localhost")
    response = client.post("/api/repos/clone", json={"full_name": "owner/repo", "target_name": "local-repo", "confirmed": True})
    assert response.status_code == 200, response.text
    assert response.json()["cloned"] is True
    assert captured["args"][:3] == ["git", "clone", "--"]
    assert "shell" not in captured["kwargs"]
    assert (tmp_path / "local-repo" / ".git").is_dir()


def test_github_repo_creation_uses_confirmed_private_payload(monkeypatch):
    class FakeResponse:
        status_code = 201
        def json(self):
            return {"full_name": "test-owner/new-project", "html_url": "https://github.com/test-owner/new-project", "clone_url": "https://github.com/test-owner/new-project.git", "private": True, "default_branch": "main"}

    class FakeClient:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def post(self, url, **kwargs):
            assert url == "https://api.github.com/user/repos"
            assert kwargs["json"]["private"] is True
            assert kwargs["json"]["auto_init"] is True
            return FakeResponse()

    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(main.httpx, "AsyncClient", FakeClient)
    client = TestClient(main.app, base_url="http://localhost")
    response = client.post("/api/repos/create", json={"name": "new-project", "private": True, "confirmed": True})
    assert response.status_code == 200, response.text
    assert response.json()["created"] is True
    assert response.json()["full_name"] == "test-owner/new-project"


def test_multi_file_work_proposes_coordinated_diff_without_writing(monkeypatch, tmp_path):
    import json

    class FakeResponse:
        status_code = 200
        def raise_for_status(self): return None
        def json(self):
            return {"message": {"content": json.dumps({"files": [
                {"path": "app.py", "new_content": "def add(a, b):\n    return a + b\n"},
                {"path": "test_app.py", "new_content": "from app import add\n\ndef test_add():\n    assert add(2, 3) == 5\n"},
            ]})}}

    class FakeClient:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def post(self, *args, **kwargs): return FakeResponse()

    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "_project_path", lambda name: tmp_path)
    monkeypatch.setattr(main.httpx, "AsyncClient", FakeClient)
    (tmp_path / "app.py").write_text("def add(a, b):\n    return a - b\n")
    (tmp_path / "test_app.py").write_text("from app import add\n\ndef test_add():\n    assert add(5, 3) == 2\n")
    client = TestClient(main.app, base_url="http://localhost")
    proposed = client.post("/api/ai/propose-work", json={"project": "fixture", "paths": ["app.py", "test_app.py"], "instructions": "Implement addition and update the unit test."})
    assert proposed.status_code == 200, proposed.text
    assert len(proposed.json()["files"]) == 2
    assert "app.py" in proposed.json()["diff"] and "test_app.py" in proposed.json()["diff"]
    assert "return a - b" in (tmp_path / "app.py").read_text()
    assert "assert add(5, 3) == 2" in (tmp_path / "test_app.py").read_text()
    denied = client.post("/api/ai/apply-work", json={"proposal_id": proposed.json()["proposal_id"], "confirmed": False})
    assert denied.status_code == 400


def test_multi_file_work_applies_only_after_confirmation_and_checks_all_originals(monkeypatch, tmp_path):
    import json

    class FakeResponse:
        status_code = 200
        def raise_for_status(self): return None
        def json(self):
            return {"message": {"content": json.dumps({"files": [
                {"path": "app.py", "new_content": "def add(a, b):\n    return a + b\n"},
                {"path": "test_app.py", "new_content": "def test_add():\n    assert 2 + 3 == 5\n"},
            ]})}}

    class FakeClient:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def post(self, *args, **kwargs): return FakeResponse()

    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "_project_path", lambda name: tmp_path)
    monkeypatch.setattr(main.httpx, "AsyncClient", FakeClient)
    (tmp_path / "app.py").write_text("def add(a, b):\n    return a - b\n")
    (tmp_path / "test_app.py").write_text("def test_add():\n    assert 2 - 3 == -1\n")
    client = TestClient(main.app, base_url="http://localhost")
    proposed = client.post("/api/ai/propose-work", json={"project": "fixture", "paths": ["app.py", "test_app.py"], "instructions": "Implement addition and tests."})
    assert proposed.status_code == 200, proposed.text
    proposal_id = proposed.json()["proposal_id"]
    (tmp_path / "test_app.py").write_text("# changed after review\n")
    conflict = client.post("/api/ai/apply-work", json={"proposal_id": proposal_id, "confirmed": True})
    assert conflict.status_code == 409
    assert "return a - b" in (tmp_path / "app.py").read_text()
    (tmp_path / "test_app.py").write_text("def test_add():\n    assert 2 - 3 == -1\n")
    applied = client.post("/api/ai/apply-work", json={"proposal_id": proposal_id, "confirmed": True})
    assert applied.status_code == 200, applied.text
    assert "return a + b" in (tmp_path / "app.py").read_text()
    assert "assert 2 + 3 == 5" in (tmp_path / "test_app.py").read_text()


def test_multi_file_work_rejects_destructive_rewrite_without_explicit_request(monkeypatch, tmp_path):
    import json

    class FakeResponse:
        status_code = 200
        def raise_for_status(self): return None
        def json(self):
            return {"message": {"content": json.dumps({"files": [
                {"path": "app.py", "new_content": "def safe():\n    return True\n"},
            ]})}}

    class FakeClient:
        def __init__(self, *args, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): return None
        async def post(self, *args, **kwargs): return FakeResponse()

    original = "\n".join(f"def function_{i}(): return {i}" for i in range(25)) + "\n"
    monkeypatch.setattr(main, "APP_MODE", "local")
    monkeypatch.setattr(main, "_project_path", lambda name: tmp_path)
    monkeypatch.setattr(main.httpx, "AsyncClient", FakeClient)
    (tmp_path / "app.py").write_text(original)
    client = TestClient(main.app, base_url="http://localhost")
    response = client.post("/api/ai/propose-work", json={"project": "fixture", "paths": ["app.py"], "instructions": "Add a short docstring only; preserve all existing functions."})
    assert response.status_code == 422
    assert "remove or alter too much existing code" in response.json()["detail"]
    assert (tmp_path / "app.py").read_text() == original

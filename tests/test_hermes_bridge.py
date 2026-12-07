from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException

from app import main


def test_rz_hermes_url_is_pinned_to_isolated_engine(monkeypatch):
    monkeypatch.setattr(main, "RZ_HERMES_BASE_URL", "http://127.0.0.1:8002")
    with pytest.raises(HTTPException) as exc:
        main._rz_hermes_base_url()
    assert exc.value.status_code == 503
    assert "isolated local engine" in str(exc.value.detail)


def test_rz_hermes_url_rejects_non_loopback(monkeypatch):
    monkeypatch.setattr(main, "RZ_HERMES_BASE_URL", "http://example.com:8007")
    with pytest.raises(HTTPException) as exc:
        main._rz_hermes_base_url()
    assert exc.value.status_code == 503


def test_rz_hermes_api_requires_its_separate_test_tenant_key(monkeypatch):
    monkeypatch.setattr(main, "RZ_HERMES_BASE_URL", "http://127.0.0.1:8007")
    monkeypatch.setattr(main, "RZ_HERMES_API_KEY", "")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main._rz_hermes_request("GET", "/v1/health"))
    assert exc.value.status_code == 503
    assert "test-tenant key" in str(exc.value.detail)


def test_domain_target_normalizes_homepage_url_to_hostname():
    assert main._normalize_hermes_target("domain", " https://DriveNest.info/ ") == "drivenest.info"
    assert main._normalize_hermes_target("domain", "DriveNest.info.") == "drivenest.info"


def test_non_domain_target_is_preserved():
    value = "https://drivenest.info/path?q=1"
    assert main._normalize_hermes_target("url", value) == value


def test_domain_target_rejects_paths_and_queries():
    with pytest.raises(HTTPException) as exc:
        main._normalize_hermes_target("domain", "https://drivenest.info/path")
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException) as exc:
        main._normalize_hermes_target("domain", "https://drivenest.info/?q=1")
    assert exc.value.status_code == 422


def test_create_refuses_to_launch_when_engine_readiness_gate_is_not_clear(monkeypatch):
    async def fake_status():
        return {"ready": False, "auth_configured": True, "readiness_prerequisites_unmet": 3}

    async def unexpected_request(*args, **kwargs):
        pytest.fail("Investigation must not be created while the engine readiness gate is blocked")

    monkeypatch.setattr(main, "_require_local_mode", lambda: None)
    monkeypatch.setattr(main, "rz_hermes_status", fake_status)
    monkeypatch.setattr(main, "_rz_hermes_request", unexpected_request)
    payload = main.HermesInvestigationRequest(
        target_type="domain", target_value="https://drivenest.info", investigation_type="osint"
    )
    with pytest.raises(HTTPException) as exc:
        asyncio.run(main.rz_hermes_create_investigation(payload))
    assert exc.value.status_code == 503
    assert "not ready" in exc.value.detail

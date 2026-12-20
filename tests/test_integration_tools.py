"""Exercise the integration safeguards without Docker access or external mail."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
import resend

from core.config import get_settings
from core.redis import redis_client
from main import app
from scripts import check_mail, check_stack


@pytest.mark.parametrize("unsafe", ["host_mount", "public_port", "old_project"])
def test_unsafe_compose_config_stops_before_starting(monkeypatch, unsafe):
    def config(command, **kwargs):
        service = {"volumes": [{"type": "tmpfs"}], "ports": [{"host_ip": "127.0.0.1"}]}
        project = command[command.index("-p") + 1]
        assert project.startswith("aerodrive-check-")
        if unsafe == "host_mount":
            service["volumes"][0]["type"] = "bind"
        elif unsafe == "public_port":
            service["ports"][0]["host_ip"] = "0.0.0.0"
        else:
            project = "existing-project"
        services = dict.fromkeys(("db", "redis", "minio"), service)
        return SimpleNamespace(stdout=json.dumps({"name": project, "services": services}))

    docker = Mock(side_effect=config)
    monkeypatch.setattr(check_stack.subprocess, "run", docker)
    with pytest.raises(RuntimeError):
        with check_stack.stack():
            pytest.fail("An unsafe project should never be started")
    docker.assert_called_once()
    assert docker.call_args.args[0][-3:] == ["config", "--format", "json"]


@pytest.mark.parametrize("accepted", [True, False])
async def test_mail_simulation_is_single_use_and_restores_config(
    db, cache, tmp_path, monkeypatch, accepted, capsys,
):
    source = tmp_path / "simulation.env"
    source.write_text("RESEND_API_KEY=temporary-test-only\n", encoding="utf-8")
    client_type = httpx.AsyncClient
    monkeypatch.setattr(check_mail.httpx, "AsyncClient", lambda **kwargs: client_type(
        transport=httpx.ASGITransport(app=app), **kwargs))
    monkeypatch.setattr(redis_client, "ttl", AsyncMock(return_value=300))
    monkeypatch.setattr(redis_client, "exists", AsyncMock(side_effect=lambda name: name in cache))
    send = Mock(return_value={"id": "only-this-message"})
    report = Mock(return_value={"last_event": "delivered"})
    monkeypatch.setattr(resend.Emails, "send", send)
    monkeypatch.setattr(resend.Emails, "get", report)
    original_key = resend.api_key
    if accepted:
        await check_mail.check_mail("http://127.0.0.1:1", source)
        report.assert_called_once_with("only-this-message")
    else:
        send.side_effect = RuntimeError("provider unavailable")
        with pytest.raises(RuntimeError, match="No retry"):
            await check_mail.check_mail("http://127.0.0.1:1", source)
        report.assert_not_called()
    send.assert_called_once()
    assert send.call_args.args[0]["to"] == ["delivered@resend.dev"]
    assert not cache and not get_settings().RESEND_API_KEY
    assert resend.api_key == original_key
    assert "temporary-test-only" not in capsys.readouterr().out

"""Opt-in Resend delivery simulation, only against check_stack's isolated API."""

import asyncio
from contextlib import ExitStack
from pathlib import Path
import secrets
from unittest.mock import patch

from dotenv import dotenv_values
import httpx
import resend
from resend.exceptions import ResendError

from core.config import get_settings
from core.redis import redis_client

RECIPIENT = "delivered@resend.dev"


async def check_mail(base: str, source: Path) -> None:
    values = dotenv_values(source, interpolate=False)
    key = values.get("RESEND_API_KEY")
    if not key:
        raise RuntimeError("Missing RESEND_API_KEY in the specified file")
    settings = get_settings()
    sender = values.get("EMAIL_FROM") or settings.EMAIL_FROM
    send = resend.Emails.send
    ids = []
    attempted = False

    def send_once(params):
        nonlocal attempted
        if attempted or params["to"] != [RECIPIENT]:
            raise RuntimeError("Only one Resend simulation is allowed")
        attempted = True
        try:
            receipt = send(params)
        except ResendError as exc:
            print("Resend rejected the request:", exc.code, exc.error_type, flush=True)
            raise
        ids.append(receipt["id"])
        return receipt

    with ExitStack() as scope:
        scope.enter_context(patch.object(settings, "RESEND_API_KEY", key))
        scope.enter_context(patch.object(settings, "EMAIL_FROM", sender))
        scope.enter_context(patch.object(resend, "api_key", key))
        scope.enter_context(patch.object(resend, "api_url", "https://api.resend.com"))
        scope.enter_context(patch.object(resend.Emails, "send", new=staticmethod(send_once)))
        async with httpx.AsyncClient(base_url=base + "/api/v1", timeout=40, trust_env=False) as api:
            response = await api.post("/auth/send-code", json={"email": RECIPIENT})
            if response.status_code != 200 or len(ids) != 1:
                raise RuntimeError(f"Resend test failed (HTTP {response.status_code}). No retry.")
            print("Resend accepted one registration email", flush=True)
            cache_key = "register_code:" + RECIPIENT
            ttl = await redis_client.ttl(cache_key)
            code = await redis_client.get(cache_key)
            if not code or not code.isdigit() or len(code) != 6 or not 0 < ttl <= 300:
                raise RuntimeError("Invalid registration code or expiry")
            response = await api.post("/auth/register", json={
                "email": RECIPIENT, "password": secrets.token_urlsafe(24), "code": code,
            })
            if response.status_code != 201 or await redis_client.exists(cache_key):
                raise RuntimeError("Registration failed or verification code remained usable")
            print(f"Verified Redis TTL ({ttl}s), registration and code removal", flush=True)

        for delay in (1, 2, 3, 5):
            await asyncio.sleep(delay)
            try:
                receipt = await asyncio.to_thread(resend.Emails.get, ids[0])
            except ResendError as exc:
                # A sending-only key cannot read delivery reports.
                print("Delivery report unavailable:", exc.code, exc.error_type)
                return
            event = receipt.get("last_event")
            if event == "delivered":
                print("Resend test delivery confirmed: delivered")
                return
            if event in {"bounced", "failed", "suppressed", "complained"}:
                raise RuntimeError("Resend delivery failed: " + event)
        print("Resend accepted the message. Delivery report still pending.")

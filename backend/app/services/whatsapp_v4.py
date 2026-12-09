"""Meta WhatsApp Cloud API v4 client, HMAC verification, and payload parser."""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.services.usage import record_usage

GRAPH_API_BASE = "https://graph.facebook.com"

_MD_HEADING_RE = re.compile(r"^[ \t]*#{1,6}[ \t]+(.+?)[ \t]*$", re.MULTILINE)
_MD_BOLD_RE = re.compile(r"\*\*[ \t]*([^*\n]+?)[ \t]*\*\*")
_MD_BOLD_UNDERSCORE_RE = re.compile(r"__[ \t]*([^_\n]+?)[ \t]*__")
_MD_BULLET_RE = re.compile(r"^[ \t]*[-*][ \t]+", re.MULTILINE)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")


def format_for_whatsapp(text: str) -> str:
    """Convert standard Markdown (**, ###, -/* bullets, [label](url)) into clean WhatsApp formatting."""
    if not text:
        return text
    out = _MD_LINK_RE.sub(r"\1: \2", text)
    out = _MD_HEADING_RE.sub(r"*\1*", out)
    out = _MD_BOLD_RE.sub(r"*\1*", out)
    out = _MD_BOLD_UNDERSCORE_RE.sub(r"*\1*", out)
    out = _MD_BULLET_RE.sub("• ", out)
    out = out.replace("**", "")
    out = _MULTI_NEWLINE_RE.sub("\n\n", out)
    return out.strip()


class WhatsAppAPIError(RuntimeError):
    """Raised when Meta Graph API returns a non-2xx response."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(f"WhatsApp Cloud API HTTP {status_code}: {message}")
        self.status_code = status_code


@dataclass(slots=True)
class InboundWhatsAppMessage:
    phone_number_id: str
    waba_id: str | None
    customer_phone: str
    customer_name: str | None
    whatsapp_msg_id: str
    text_body: str
    timestamp: str | None = None


@dataclass(slots=True)
class EmbeddedSignupResult:
    access_token: str
    waba_id: str | None = None
    phone_number_id: str | None = None
    subscribed_webhook: bool = False


def normalize_phone_digits(phone: str) -> str:
    return re.sub(r"\D+", "", phone or "")


def compute_hub_signature(raw_body: bytes, app_secret: str) -> str:
    digest = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_webhook_signature(
    raw_body: bytes,
    signature_header: str | None,
    app_secret: str,
) -> bool:
    """Verify Meta X-Hub-Signature-256 header using constant-time comparison."""
    if not signature_header or not app_secret:
        return False
    expected = compute_hub_signature(raw_body, app_secret)
    return hmac.compare_digest(signature_header.strip(), expected)


def parse_webhook_messages(payload: dict[str, Any]) -> list[InboundWhatsAppMessage]:
    """Extract inbound text messages from a Meta WhatsApp Cloud API webhook payload."""
    if payload.get("object") != "whatsapp_business_account":
        return []

    parsed: list[InboundWhatsAppMessage] = []
    for entry in payload.get("entry") or []:
        waba_id = str(entry.get("id")) if entry.get("id") is not None else None
        for change in entry.get("changes") or []:
            if change.get("field") != "messages":
                continue
            value = change.get("value") or {}
            metadata = value.get("metadata") or {}
            phone_number_id = str(metadata.get("phone_number_id") or "").strip()
            if not phone_number_id:
                continue

            contacts_map: dict[str, str] = {}
            for contact in value.get("contacts") or []:
                wa_id = str(contact.get("wa_id") or "").strip()
                name = ((contact.get("profile") or {}).get("name") or "").strip()
                if wa_id and name:
                    contacts_map[wa_id] = name

            for msg in value.get("messages") or []:
                msg_type = msg.get("type")
                if msg_type != "text":
                    continue
                text_body = ((msg.get("text") or {}).get("body") or "").strip()
                msg_id = str(msg.get("id") or "").strip()
                sender = str(msg.get("from") or "").strip()
                if not text_body or not msg_id or not sender:
                    continue

                parsed.append(
                    InboundWhatsAppMessage(
                        phone_number_id=phone_number_id,
                        waba_id=waba_id,
                        customer_phone=sender,
                        customer_name=contacts_map.get(sender),
                        whatsapp_msg_id=msg_id,
                        text_body=text_body,
                        timestamp=str(msg.get("timestamp")) if msg.get("timestamp") else None,
                    )
                )
    return parsed


class WhatsAppCloudClient:
    """Async Meta WhatsApp Cloud API & Embedded Signup v4 HTTP client."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._http_client = http_client

    async def _request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if self._http_client is not None:
            resp = await self._http_client.request(
                method, url, headers=headers, params=params, json=json_body
            )
        else:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.request(
                    method, url, headers=headers, params=params, json=json_body
                )

        if resp.status_code >= 400:
            raise WhatsAppAPIError(resp.status_code, resp.text[:300])
        return resp.json()

    async def send_text_message(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        to_phone: str,
        body: str,
    ) -> str | None:
        """Send a non-template WhatsApp text message and return the Meta wamid."""
        formatted_body = format_for_whatsapp(body)
        url = f"{GRAPH_API_BASE}/{self.settings.whatsapp_api_version}/{phone_number_id}/messages"
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": normalize_phone_digits(to_phone),
            "type": "text",
            "text": {"preview_url": ("http://" in formatted_body or "https://" in formatted_body), "body": formatted_body},
        }
        started = time.monotonic()
        try:
            res = await self._request(
                "POST",
                url,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json",
                },
                json_body=payload,
            )
        except Exception as exc:
            await record_usage(
                kind="whatsapp_send",
                provider="meta_whatsapp",
                success=False,
                error=str(exc),
                latency_ms=int((time.monotonic() - started) * 1000),
            )
            raise
        await record_usage(
            kind="whatsapp_send",
            provider="meta_whatsapp",
            latency_ms=int((time.monotonic() - started) * 1000),
        )
        messages = res.get("messages") or []
        return str(messages[0]["id"]) if messages and "id" in messages[0] else None

    async def send_typing_indicator(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        message_id: str,
    ) -> bool:
        """Mark inbound message as read and display WhatsApp typing indicator until reply is sent."""
        url = f"{GRAPH_API_BASE}/{self.settings.whatsapp_api_version}/{phone_number_id}/messages"
        payload = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
            "typing_indicator": {"type": "text"},
        }
        res = await self._request(
            "POST",
            url,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
            },
            json_body=payload,
        )
        return bool(res.get("success", True))

    async def subscribe_waba(self, *, waba_id: str, access_token: str) -> bool:
        """Subscribe this app to a WABA so its inbound messages reach our webhook."""
        sub_url = f"{GRAPH_API_BASE}/{self.settings.whatsapp_api_version}/{waba_id}/subscribed_apps"
        sub_res = await self._request(
            "POST",
            sub_url,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        return bool(sub_res.get("success", True))

    async def exchange_embedded_signup_code(
        self,
        *,
        code: str,
        waba_id: str | None = None,
        phone_number_id: str | None = None,
    ) -> EmbeddedSignupResult:
        """Exchange Meta Embedded Signup v4 auth code for an access token & subscribe WABA."""
        token_url = f"{GRAPH_API_BASE}/{self.settings.whatsapp_api_version}/oauth/access_token"
        token_res = await self._request(
            "GET",
            token_url,
            params={
                "client_id": self.settings.whatsapp_app_id,
                "client_secret": self.settings.whatsapp_app_secret,
                "code": code,
            },
        )
        access_token = str(token_res["access_token"])

        subscribed = False
        if waba_id:
            subscribed = await self.subscribe_waba(waba_id=waba_id, access_token=access_token)

        return EmbeddedSignupResult(
            access_token=access_token,
            waba_id=waba_id,
            phone_number_id=phone_number_id,
            subscribed_webhook=subscribed,
        )

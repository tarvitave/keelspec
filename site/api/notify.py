"""Tell the site owner about a new contact message, by email through Postmark.

The address comes from CONTACT_ALERT_TO in the server's .env and never appears on
the site. Sending happens on a background thread so the form answers at once, and
every failure is logged rather than raised: the message is already stored, and
/admin/messages is the record either way.
"""
from __future__ import annotations

import os
import threading
import time

import httpx

POSTMARK_TOKEN = os.getenv("POSTMARK_TOKEN", "")
FROM_EMAIL = os.getenv("NEWSLETTER_FROM", "marketing@keelspec.com")
ALERT_TO = os.getenv("CONTACT_ALERT_TO", "")
DAILY_CAP = int(os.getenv("CONTACT_ALERT_DAILY_CAP", "50"))
SITE = "https://keelspec.com"

_lock = threading.Lock()
_sent: list[float] = []


def _under_cap() -> bool:
    """At most DAILY_CAP alerts in any 24 hours, so a flood of form spam cannot
    flood the inbox or the Postmark account. Messages past the cap are still
    stored and shown in /admin/messages."""
    cutoff = time.time() - 86400
    with _lock:
        _sent[:] = [t for t in _sent if t > cutoff]
        if len(_sent) >= DAILY_CAP:
            return False
        _sent.append(time.time())
        return True


def contact_payload(name: str, email: str, subject: str, message: str) -> dict:
    topic = subject or "general"
    return {
        "From": FROM_EMAIL,
        "To": ALERT_TO,
        "ReplyTo": email,
        "Subject": f"[keelspec.com] {topic}: message from {name}"[:200],
        "TextBody": (f"{name} <{email}> wrote through the contact form ({topic}):\n\n"
                     f"{message}\n\n"
                     f"Reply to this email to answer them. All messages: {SITE}/admin/messages\n"),
        "MessageStream": "outbound",
    }


def _send(payload: dict) -> None:
    try:
        r = httpx.post("https://api.postmarkapp.com/email",
                       headers={"X-Postmark-Server-Token": POSTMARK_TOKEN,
                                "Accept": "application/json"},
                       json=payload, timeout=15)
        if r.status_code >= 300:
            print(f"[contact-alert] Postmark refused: HTTP {r.status_code}", flush=True)
    except httpx.HTTPError as exc:
        print(f"[contact-alert] send failed: {exc}", flush=True)


def contact_alert(name: str, email: str, subject: str, message: str) -> bool:
    """Queue an alert. False when alerts are not configured or the cap is reached."""
    if not (POSTMARK_TOKEN and ALERT_TO):
        return False
    if not _under_cap():
        print("[contact-alert] daily cap reached; message stored without an alert",
              flush=True)
        return False
    threading.Thread(target=_send, args=(contact_payload(name, email, subject, message),),
                     daemon=True).start()
    return True

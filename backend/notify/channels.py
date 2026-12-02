"""Delivery of alerts: in-app notification + email (Django mail), SMS (Africa's Talking), WhatsApp (Meta Cloud API).

WhatsApp note: Meta only lets a business start a conversation with an approved template message; plain
text is delivered when the recipient has messaged the shop's WhatsApp number in the last 24 hours.
"""
import logging
import re

import requests
from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from core.live import broadcast
from core.models import Notification

from .models import NotificationSettings, OutboundMessage

log = logging.getLogger(__name__)
TIMEOUT = 20


def settings_for(business):
    obj, _ = NotificationSettings.objects.get_or_create(business=business)
    return obj


def to_msisdn(phone):
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("0") and len(digits) == 10:
        digits = "254" + digits[1:]
    return digits


def _sms(cfg, to, body):
    host = "https://api.sandbox.africastalking.com" if cfg.sms_username == "sandbox" else "https://api.africastalking.com"
    data = {"username": cfg.sms_username, "to": ",".join(f"+{to_msisdn(t)}" for t in to), "message": body}
    if cfg.sms_sender_id:
        data["from"] = cfg.sms_sender_id
    r = requests.post(f"{host}/version1/messaging", data=data, timeout=TIMEOUT,
                      headers={"apiKey": cfg.sms_api_key, "Accept": "application/json"})
    if r.status_code >= 400:
        raise RuntimeError(f"SMS provider error {r.status_code}: {r.text[:150]}")
    recipients = (r.json().get("SMSMessageData") or {}).get("Recipients") or []
    bad = [x for x in recipients if x.get("status") not in ("Success", "Sent")]
    if recipients and len(bad) == len(recipients):
        raise RuntimeError(bad[0].get("status", "rejected"))
    return ",".join(x.get("messageId", "") for x in recipients)


def _whatsapp(cfg, to, body):
    r = requests.post(f"https://graph.facebook.com/v20.0/{cfg.whatsapp_phone_number_id}/messages", timeout=TIMEOUT,
                      headers={"Authorization": f"Bearer {cfg.whatsapp_token}"},
                      json={"messaging_product": "whatsapp", "to": to_msisdn(to), "type": "text", "text": {"body": body[:4000]}})
    data = r.json() if r.content else {}
    if r.status_code >= 400:
        raise RuntimeError((data.get("error") or {}).get("message", f"WhatsApp error {r.status_code}"))
    return (data.get("messages") or [{}])[0].get("id", "")


def deliver(msg: OutboundMessage):
    cfg = settings_for(msg.business)
    try:
        if msg.channel == "email":
            send_mail(msg.subject or "Ciron", msg.body, getattr(settings, "DEFAULT_FROM_EMAIL", None), [msg.to])
        elif msg.channel == "sms":
            if not (cfg.sms_username and cfg.sms_api_key):
                raise RuntimeError("SMS account not set up")
            msg.provider_ref = _sms(cfg, [msg.to], msg.body)[:120]
        elif msg.channel == "whatsapp":
            if not (cfg.whatsapp_phone_number_id and cfg.whatsapp_token):
                raise RuntimeError("WhatsApp account not set up")
            msg.provider_ref = _whatsapp(cfg, msg.to, msg.body)[:120]
        msg.status, msg.error, msg.sent_at = "sent", "", timezone.now()
    except Exception as e:  # noqa: BLE001 - every provider failure is recorded on the message
        log.warning("Delivery %s to %s failed: %s", msg.channel, msg.to, e)
        msg.status, msg.error = "failed", str(e)[:255]
    msg.save()
    return msg


def alert(business, *, kind, title, message, level="info", link="", sms_text=None, owner_channels=True):
    """In-app notification for managers, plus the owner's chosen channels."""
    Notification.objects.create(business=business, kind=kind, level=level, title=title, message=message, link=link)
    broadcast(business.pk, "notification", kind=kind, title=title)
    if not owner_channels:
        return
    cfg = settings_for(business)
    out = []
    if cfg.email_enabled:
        out += [OutboundMessage(business=business, channel="email", kind=kind, to=e, subject=f"{business.name}: {title}",
                                body=f"{title}\n\n{message}\n\n— Ciron") for e in cfg.emails()]
    short = sms_text or f"{business.name}: {title}. {message}"[:459]
    if cfg.sms_enabled:
        out += [OutboundMessage(business=business, channel="sms", kind=kind, to=p, body=short) for p in cfg.phones()]
    if cfg.whatsapp_enabled:
        out += [OutboundMessage(business=business, channel="whatsapp", kind=kind, to=p, body=f"*{title}*\n{message}") for p in cfg.phones()]
    for m in out:
        m.save()
        deliver(m)


def message_customer(business, customer, *, kind, body, channel="sms"):
    if not customer.phone:
        return None
    m = OutboundMessage.objects.create(business=business, channel=channel, kind=kind, to=customer.phone, body=body)
    return deliver(m)

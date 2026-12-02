"""Live updates pushed to open browsers over WebSockets (Django Channels).

Every signed-in screen joins its shop's group; events are small hints ("a sale completed", "stock of
product 12 changed", "M-Pesa payment received") and the screen re-fetches what it shows.
"""
import logging

from asgiref.sync import async_to_sync
from django.db import transaction

log = logging.getLogger(__name__)


def group(business_id):
    return f"biz-{business_id}"


def broadcast(business_id, type_, **payload):
    """Send after the current transaction commits, so listeners never see uncommitted data."""

    def send():
        try:
            from channels.layers import get_channel_layer

            layer = get_channel_layer()
            if layer is not None:
                async_to_sync(layer.group_send)(group(business_id), {"type": "live.event", "event": {"type": type_, **payload}})
        except Exception:  # noqa: BLE001 - live updates are best effort; never break a sale for them
            log.debug("live broadcast failed", exc_info=True)

    transaction.on_commit(send)

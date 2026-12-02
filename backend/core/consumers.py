from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .live import group


@database_sync_to_async
def user_from_token(token):
    from rest_framework_simplejwt.exceptions import TokenError
    from rest_framework_simplejwt.tokens import AccessToken

    from accounts.models import User

    try:
        data = AccessToken(token)
    except TokenError:
        return None
    return User.objects.filter(pk=data.get("user_id"), is_active=True).select_related("business").first()


class LiveConsumer(AsyncJsonWebsocketConsumer):
    """ws://<host>/ws/live/?token=<JWT access token>"""

    async def connect(self):
        token = (parse_qs(self.scope.get("query_string", b"").decode()).get("token") or [""])[0]
        user = await user_from_token(token)
        if user is None or user.business_id is None or not user.business.is_active:
            await self.close(code=4401)
            return
        self.group_name = group(user.business_id)
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        await self.send_json({"type": "hello"})

    async def disconnect(self, code):
        if getattr(self, "group_name", None):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if content.get("type") == "ping":
            await self.send_json({"type": "pong"})

    async def live_event(self, message):
        await self.send_json(message["event"])

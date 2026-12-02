"""WebSocket live updates: authentication and a sale event reaching the shop's open screens only."""
from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.core.cache import cache
from django.test import TransactionTestCase
from rest_framework.test import APIClient

from config.asgi import application


class LiveTests(TransactionTestCase):
    def setUp(self):
        cache.clear()

    def register(self, sub):
        c = APIClient()
        r = c.post("/api/auth/register/", {"business_name": sub, "subdomain": sub, "owner_name": "O", "username": "owner",
                                           "password": "secret123"}, format="json")
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        return c, r.data["access"], r.data

    def test_events_reach_own_shop_only(self):
        c, token, data = self.register("duka")
        _, other_token, _ = self.register("other")
        pcs = c.get("/api/units/").data
        unit = (pcs["results"] if isinstance(pcs, dict) else pcs)[0]["id"]
        p = c.post("/api/products/", {"name": "Tea", "unit": unit, "retail_price": "50", "opening_stock": "10"}, format="json").data

        async def scenario():
            bad = WebsocketCommunicator(application, "/ws/live/?token=nope")
            connected, code = await bad.connect()
            assert not connected
            mine = WebsocketCommunicator(application, f"/ws/live/?token={token}")
            theirs = WebsocketCommunicator(application, f"/ws/live/?token={other_token}")
            assert (await mine.connect())[0] and (await theirs.connect())[0]
            assert (await mine.receive_json_from())["type"] == "hello"
            assert (await theirs.receive_json_from())["type"] == "hello"
            from channels.db import database_sync_to_async
            r = await database_sync_to_async(c.post)("/api/sales/checkout/", {"items": [{"product": p["id"], "quantity": 1}],
                                                     "payments": [{"method": "cash", "amount": "50"}]}, format="json")
            assert r.status_code == 201, r.data
            ev = await mine.receive_json_from(timeout=3)
            assert ev["type"] == "sale" and ev["products"] == [p["id"]], ev
            assert await theirs.receive_nothing(timeout=0.3)
            await mine.disconnect()
            await theirs.disconnect()

        async_to_sync(scenario)()

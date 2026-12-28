import json
from typing import Any, cast

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.contrib.auth import HASH_SESSION_KEY, SESSION_KEY, get_user_model
from django.contrib.sessions.models import Session
from django.utils import timezone
from django.utils.crypto import constant_time_compare

from apps.businesses.access import accessible_businesses, module_access
from apps.common.json_contract import invalid_constant, unique_pairs, validate_keys
from apps.observability.metrics import WEBSOCKET_EVENTS, WEBSOCKETS
from apps.support.models import SupportRequest
from apps.users.models import User


class BusinessEventsConsumer(AsyncJsonWebsocketConsumer):
    subscribed_groups: set[str]
    counted: bool

    @database_sync_to_async
    def allowed_resources(self) -> dict[str, bool]:
        scoped_user = self.scope.get("user")
        if not scoped_user or not scoped_user.is_authenticated:
            return {}
        user = get_user_model().objects.filter(pk=scoped_user.pk, is_active=True).first()
        if user is None:
            return {}
        session = self.scope.get("session")
        if session is None or not session.session_key:
            return {}
        row = Session.objects.filter(session_key=session.session_key, expire_date__gt=timezone.now()).first()
        if row is None:
            return {}
        decoded = row.get_decoded()
        auth_hash = decoded.get(HASH_SESSION_KEY, "")
        if str(decoded.get(SESSION_KEY)) != str(user.pk) or not any(
            constant_time_compare(auth_hash, candidate)
            for candidate in (user.get_session_auth_hash(), *user.get_session_auth_fallback_hash())
        ):
            return {}
        business = accessible_businesses(cast(User, user)).filter(pk=self.business_id).first()
        return {grant.code: grant.can_administer for grant in module_access(cast(User, user), business)} if business else {}

    async def sync_groups(self, resources: set[str]) -> bool:
        next_groups = {f"business.{self.business_id}.{resource}" for resource in resources}
        changed = next_groups != self.subscribed_groups
        for group in self.subscribed_groups - next_groups:
            await self.channel_layer.group_discard(group, self.channel_name)
        for group in next_groups - self.subscribed_groups:
            await self.channel_layer.group_add(group, self.channel_name)
        self.subscribed_groups = next_groups
        return changed

    async def connect(self) -> None:
        self.business_id = self.scope["url_route"]["kwargs"]["business_id"]
        self.subscribed_groups = set()
        self.counted = False
        resources = await self.allowed_resources()
        if not resources:
            WEBSOCKET_EVENTS.labels("denied").inc()
            await self.close(code=4403)
            return
        await self.sync_groups(set(resources))
        await self.accept()
        WEBSOCKETS.inc()
        self.counted = True
        WEBSOCKET_EVENTS.labels("connected").inc()

    async def disconnect(self, close_code: int) -> None:
        for group in getattr(self, "subscribed_groups", set()):
            await self.channel_layer.group_discard(group, self.channel_name)
        if getattr(self, "counted", False):
            WEBSOCKETS.dec()
            WEBSOCKET_EVENTS.labels("disconnected").inc()
            self.counted = False

    async def refresh_permissions(self) -> dict[str, bool]:
        resources = await self.allowed_resources()
        if not resources:
            await self.sync_groups(set())
            WEBSOCKET_EVENTS.labels("revoked").inc()
            await self.close(code=4403)
            return {}
        if await self.sync_groups(set(resources)):
            await self.send_json({"type": "permissions_changed"})
        return resources

    async def receive(
        self, text_data: str | None = None, bytes_data: bytes | None = None, **kwargs: Any
    ) -> None:
        try:
            if text_data is None or len(text_data) > 4096:
                raise ValueError("Se requiere JSON de texto.")
            content = json.loads(text_data, object_pairs_hook=unique_pairs, parse_constant=invalid_constant)
            validate_keys(content)
        except (ValueError, RecursionError):
            await self.close(code=4400)
            return
        await self.receive_json(content, **kwargs)

    async def receive_json(self, content: Any, **kwargs: Any) -> None:
        if content == {"type": "ping"}:
            if await self.refresh_permissions():
                await self.send_json({"type": "pong"})
        else:
            await self.close(code=4400)

    @database_sync_to_async
    def owns_support_request(self, aggregate_id: str) -> bool:
        return SupportRequest.objects.filter(
            business_id=self.business_id, pk=aggregate_id, reporter_id=self.scope["user"].pk
        ).exists()

    async def resource_changed(self, event: dict[str, Any]) -> None:
        message = event["message"]
        resources = await self.refresh_permissions()
        if message["resource"] not in resources:
            WEBSOCKET_EVENTS.labels("filtered").inc()
            return
        if message["resource"] == "support" and not resources["support"]:
            if not await self.owns_support_request(message["aggregate_id"]):
                WEBSOCKET_EVENTS.labels("filtered").inc()
                return
        # These modules have additional per-record grants. The message can
        # invalidate a listing without disclosing the restricted record key.
        if message["resource"] in {
            "attachments", "emails", "folders", "recurring_transactions",
            "document_templates", "customer_portals", "integrations",
        }:
            message = {
                "event_type": "resource_changed",
                "resource": message["resource"],
            }
        validate_keys(message)
        await self.send_json(message)
        WEBSOCKET_EVENTS.labels("sent").inc()

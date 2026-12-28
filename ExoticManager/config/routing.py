from django.urls import path

from apps.integrations.consumers import BusinessEventsConsumer

websocket_urlpatterns = [
    path("ws/businesses/<uuid:business_id>/events/", BusinessEventsConsumer.as_asgi()),
]

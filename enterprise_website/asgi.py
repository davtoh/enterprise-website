"""
ASGI config for enterprise_website project.

It exposes the ASGI callable as a module-level variable named ``application``.

For Channels 4.x + Django 5.x:
ProtocolTypeRouter routes 'http' requests through Django's ASGI application
and 'websocket' requests through Channels routing.
"""

import os
from django.core.asgi import get_asgi_application
from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "enterprise_website.settings")

# Initialize Django ASGI application early to ensure the AppRegistry is populated
# before importing code that may import ORM models.
django_asgi_app = get_asgi_application()

import task_runner.routing  # noqa: E402

application = ProtocolTypeRouter({
    "http": django_asgi_app,
    # Matches enterprise_website/routing.py and Dockerfile Daphne CMD.
    # Optional origin guard: AllowedHostsOriginValidator(AuthMiddlewareStack(URLRouter(...)))
    "websocket": AuthMiddlewareStack(
        URLRouter(task_runner.routing.websocket_urlpatterns)
    ),
})

"""
Integrations configuration for enterprise_website project.

Includes Logging, REST Framework, Email, Celery tasks, and
Intelligent Tracker Edge AI microservice configuration.
"""

import os
import sys
from enterprise_website.settings.base import KEYS, TIME_ZONE
from enterprise_website.settings.storage import REDIS_URL

# Email backend configuration (strictly env-driven; no hardcoded localhost/port fallback)
EMAIL_BACKEND = os.getenv('EMAIL_BACKEND', 'django.core.mail.backends.console.EmailBackend')
EMAIL_HOST = os.getenv('EMAIL_HOST', '')
_raw_email_port = os.getenv('EMAIL_PORT', '').strip()
EMAIL_PORT = int(_raw_email_port) if _raw_email_port.isdigit() else 0

# logging  https://docs.djangoproject.com/en/dev/topics/logging/
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '%(levelname)s %(asctime)s %(module)s %(process)d %(thread)d %(message)s'
        },
        'simple': {
            'format': '%(levelname)s %(message)s'
        },
    },
    'filters': {
        #'special': {
        #    '()': 'project.logging.SpecialFilter',
        #    'foo': 'bar',
        #},
        'require_debug_true': {
            '()': 'django.utils.log.RequireDebugTrue',
        },
    },
    'handlers': {
        'null': {
            'level': 'DEBUG',
            'class': 'logging.NullHandler',
        },
        'console':{
            'level': 'DEBUG',
            'class': 'logging.StreamHandler',
            'formatter': 'simple'
        },
        'mail_admins': {
            'level': 'ERROR',
            'class': 'django.utils.log.AdminEmailHandler',
            'filters': [], #['special']
        }
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'propagate': True,
            'level': os.getenv('DJANGO_LOG_LEVEL', 'INFO'),
        },
        'django.request': {
            'handlers': ['console', 'mail_admins'],
            'level': 'ERROR',
            'propagate': False,
        },
    }
}

# django-rest-framework
REST_FRAMEWORK = {
    # Use Django's standard `django.contrib.auth` permissions,
    # or allow read-only access for unauthenticated users.
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.DjangoModelPermissionsOrAnonReadOnly'
    ],
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
    ],
    # allows you to control how many objects per page are returned
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 10
}

SPECTACULAR_SETTINGS = {
    'TITLE': 'Enterprise Website Platform API',
    'DESCRIPTION': 'Unified versioned REST API gateway for platform plugins and Edge AI integrations.',
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
}

# Celery Configuration
# https://docs.celeryq.dev/en/stable/django/first-steps-with-django.html
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", REDIS_URL)
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", REDIS_URL)
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_TRACK_STARTED = True
CELERY_TASK_TIME_LIMIT = 30 * 60  # 30 minutes
CELERY_TASK_ALWAYS_EAGER = (
    os.getenv("CELERY_TASK_ALWAYS_EAGER", "False").lower() in ("true", "1", "t")
    or "pytest" in sys.modules
    or "test" in sys.argv
)
CELERY_TASK_EAGER_PROPAGATES = True

# Periodic Celery Beat Scheduled Tasks
CELERY_BEAT_SCHEDULE = {
    'crm_process_email_sequences': {
        'task': 'crm.process_email_sequences',
        'schedule': 300.0,  # every 5 minutes
    },
    'erp_check_low_stock_alerts': {
        'task': 'erp.check_low_stock_alerts',
        'schedule': 3600.0,  # every hour
    },
}

# Intelligent Tracker Edge AI Microservice Integration
# Leave INTELLIGENT_TRACKER_BASE_URL empty to keep demo/per-camera URLs only.
INTELLIGENT_TRACKER_BASE_URL = os.getenv(
    "INTELLIGENT_TRACKER_BASE_URL",
    "",
).strip().rstrip("/")
# Always set INTELLIGENT_TRACKER_SECRET_KEY via environment or keys.json in production.
# Fails closed to "" when unset so HMAC verification rejects unsigned/misconfigured requests.
INTELLIGENT_TRACKER_SECRET_KEY = os.getenv(
    "INTELLIGENT_TRACKER_SECRET_KEY",
    KEYS.get("INTELLIGENT_TRACKER_SECRET_KEY", ""),
).strip()
# Optional comma-separated allowlist of trusted private/LAN edge tracker hosts, IPs, or CIDRs
# (e.g. "192.168.10.20,10.0.0.0/24,edge.local"). Metadata endpoints remain blocked unconditionally.
INTELLIGENT_TRACKER_ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("INTELLIGENT_TRACKER_ALLOWED_HOSTS", "").split(",")
    if host.strip()
]


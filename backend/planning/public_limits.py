"""PostgreSQL-backed write limits shared by hosted Django instances."""

import datetime
from ipaddress import ip_address

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import PermissionDenied, Throttled

from config.exceptions import ServiceUnavailable
from planning.models import PublicRequestWindow


def check_public_write(request, *, chat: bool = False) -> None:
    if chat and settings.EXTERNAL_PROVIDERS_DISABLED:
        raise ServiceUnavailable("External travel providers are temporarily disabled.")
    if not settings.PUBLIC_GUEST_LIMITS:
        return
    try:
        client = str(ip_address(request.headers.get("X-Traveller-Client-IP", "")))
    except ValueError:
        raise PermissionDenied("The API proxy could not verify this connection.") from None

    now = timezone.now()
    minute = now.replace(second=0, microsecond=0) + datetime.timedelta(minutes=1)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0) + datetime.timedelta(days=1)
    start_of_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    next_month = (start_of_month + datetime.timedelta(days=32)).replace(day=1)
    client_key = salted_hmac("traveller.public.write", client, algorithm="sha256").hexdigest()

    with transaction.atomic(), connection.cursor() as cursor:
        if chat:
            _consume(cursor, "chat-month", now, next_month, settings.PUBLIC_CHAT_MONTHLY_LIMIT)
            _consume(cursor, "chat-day", now, midnight, settings.PUBLIC_CHAT_DAILY_LIMIT)
        _consume(cursor, f"client:{client_key}", now, minute, settings.PUBLIC_WRITE_MINUTE_LIMIT)
    PublicRequestWindow.objects.filter(expires_at__lt=now - datetime.timedelta(days=1)).delete()


def _consume(cursor, key, now, expires_at, limit):
    cursor.execute(
        """
        INSERT INTO planning_publicrequestwindow AS existing (key, expires_at, count)
        VALUES (%s, %s, 1)
        ON CONFLICT (key) DO UPDATE SET
            expires_at = CASE WHEN existing.expires_at <= %s THEN EXCLUDED.expires_at ELSE existing.expires_at END,
            count = CASE WHEN existing.expires_at <= %s THEN 1 ELSE existing.count + 1 END
        WHERE existing.expires_at <= %s OR existing.count < %s
        RETURNING count
        """,
        [key, expires_at, now, now, now, limit],
    )
    if cursor.fetchone() is None:
        raise Throttled(wait=(expires_at - now).total_seconds(),
                        detail="The guest request limit was reached. Please try again later.")

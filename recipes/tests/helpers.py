from datetime import datetime

from rest_framework import serializers


def api_datetime(value: datetime) -> str:
    """Formats a datetime the way the API returns it (ISO 8601, UTC as 'Z')."""
    return serializers.DateTimeField().to_representation(value)

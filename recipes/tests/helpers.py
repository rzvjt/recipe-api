from datetime import datetime

from rest_framework import serializers


def api_datetime(value: datetime) -> str:
    """Formats a datetime the way the API returns it (ISO 8601, UTC as 'Z')."""
    return serializers.DateTimeField().to_representation(value)


def assert_quota_exceeded(test, response, limit: int, hours: int):
    """A content quota rejection: 429, and when a slot can free up, a Retry-After within the window."""
    test.assertEqual(response.status_code, 429)
    test.assertIn('detail', response.data)
    if limit > 0:
        test.assertTrue(0 < int(response['Retry-After']) <= hours * 3600)
    else:
        test.assertFalse(response.has_header('Retry-After'))


def api_url(path: str) -> str:
    """A media URL as viewsets return it: absolute, built from the test client's host."""
    return f'http://testserver{path}'

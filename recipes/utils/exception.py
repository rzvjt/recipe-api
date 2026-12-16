import logging

from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

log = logging.getLogger(__name__)


class Banned(PermissionDenied):
    default_detail = 'You have been banned.'
    default_code = 'banned'


class ContentLimitException(Exception):
    """Replaced by DRF throttling in a later step."""

    def __init__(self, limit):
        self.limit = limit


def handler(exc, context):
    if isinstance(exc, ContentLimitException):
        return Response(data={'detail': exc.limit}, status=status.HTTP_400_BAD_REQUEST)
    # Imported here: rest_framework.views loads the authentication classes, which import this module.
    from rest_framework.views import exception_handler

    response = exception_handler(exc, context)
    if response is None:
        # Unhandled errors: log the traceback and answer with JSON instead of Django's HTML error page.
        log.exception('Internal server error', exc_info=exc)
        return Response(data={'detail': 'Internal server error.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    return response

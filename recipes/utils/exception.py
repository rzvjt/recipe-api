import logging

from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

log = logging.getLogger(__name__)


class Banned(PermissionDenied):
    default_detail = 'You have been banned.'
    default_code = 'banned'


def handler(exc, context):
    """DRF's handler, plus a JSON body (instead of Django's HTML page) for unhandled errors."""
    # Imported here: rest_framework.views loads the authentication classes, which import this module.
    from rest_framework.views import exception_handler

    response = exception_handler(exc, context)
    if response is None:
        log.exception('Internal server error', exc_info=exc)
        return Response(data={'detail': 'Internal server error.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    return response

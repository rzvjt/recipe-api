import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from config.urls import router

ENDPOINTS_MD = Path(settings.BASE_DIR) / 'ENDPOINTS.md'

# `GET /recipes/{id}/photos/{photo_id}/` as written in the endpoint tables
DOCUMENTED = re.compile(r'`(GET|POST|PUT|PATCH|DELETE) (/[^`\s]*)`')
PLACEHOLDER = re.compile(r'\{[^}]*\}')
URL_PARAM = re.compile(r'\(\?P<\w+>[^)]*\)')


def routed_endpoints() -> set[str]:
    """'METHOD /path/' for every route the API router serves, path parameters written as {}."""
    endpoints = set()
    for url in router.urls:
        path = '/' + URL_PARAM.sub('{}', url.pattern.regex.pattern.removeprefix('^').removesuffix('$'))
        for method in url.callback.actions:
            # DRF adds 'head' to this dict the first time a GET is served; HEAD and OPTIONS go undocumented
            if method not in ('head', 'options'):
                endpoints.add(f'{method.upper()} {path}')
    return endpoints


def documented_endpoints() -> set[str]:
    text = ENDPOINTS_MD.read_text(encoding='utf-8')
    return {f'{method} {PLACEHOLDER.sub("{}", path)}' for method, path in DOCUMENTED.findall(text)}


class EndpointsDocumentedTest(SimpleTestCase):
    """ENDPOINTS.md lists exactly the routes the router serves (the media route is documented in prose)."""

    def test_every_route_is_documented(self):
        self.assertEqual(sorted(routed_endpoints() - documented_endpoints()), [])

    def test_every_documented_endpoint_exists(self):
        self.assertEqual(sorted(documented_endpoints() - routed_endpoints()), [])

    def test_routes_are_found(self):
        # guards against the parsing above silently matching nothing
        self.assertIn('GET /recipes/{}/', routed_endpoints())
        self.assertIn('PATCH /recipes/{}/photos/{}/', routed_endpoints())
        self.assertIn('PUT /auth/email-verification/', routed_endpoints())

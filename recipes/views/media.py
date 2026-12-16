from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404
from django.views.decorators.http import require_safe


@require_safe
def serve(request, path: str):
    """
    Uploaded files under MEDIA_ROOT, when they are stored locally (not on S3). A plain Django view: no API
    authentication or content negotiation is involved in serving a public photo.

    Anything that resolves outside MEDIA_ROOT (../, absolute paths, symlinks) is a 404, the same as a missing
    file, so the response does not reveal what exists elsewhere on disk.
    """
    root = Path(settings.MEDIA_ROOT).resolve()
    target = (root / path).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise Http404()
    # FileResponse streams the file and sets Content-Type and Content-Length from it.
    return FileResponse(target.open('rb'))

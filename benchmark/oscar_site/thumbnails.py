"""Serve images at their original size: the shop has no thumbnail library installed.

The seeded products have no photos, so every product shows Oscar's placeholder. It ships as
a static file, which the shop serves; media uploads are not served (DEBUG is off).
"""

from types import SimpleNamespace

from django.conf import settings
from oscar.core.thumbnails import AbstractThumbnailer


class Original(AbstractThumbnailer):
    def generate_thumbnail(self, source, **opts):
        if str(source) == settings.OSCAR_MISSING_IMAGE_URL:
            return SimpleNamespace(url=f"{settings.STATIC_URL}oscar/img/image_not_found.jpg")
        return SimpleNamespace(url=f"{settings.MEDIA_URL}{source}")

    def delete_thumbnails(self, source):
        return None

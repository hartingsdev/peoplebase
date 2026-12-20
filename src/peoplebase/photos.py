"""Turns an uploaded image into a small contact photo."""

import io

from PIL import Image, ImageOps

from .i18n import t
from .vcard import InvalidInput

MAX_EDGE = 720


def shrink(image: bytes) -> bytes:
    """JPEG, the right way up, 720 pixels at most, without the place and other details of the shot."""
    try:
        with Image.open(io.BytesIO(image), formats=["JPEG", "PNG", "WEBP"]) as opened:
            photo = ImageOps.exif_transpose(opened)
            photo.thumbnail((MAX_EDGE, MAX_EDGE))
            flat = Image.new("RGB", photo.size, "white")
            photo = photo.convert("RGBA")
            flat.paste(photo, mask=photo.getchannel("A"))
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        raise InvalidInput(t("That isn’t a readable photo. JPEG, PNG and WebP work.")) from error
    target = io.BytesIO()
    flat.save(target, "JPEG", quality=85)
    return target.getvalue()

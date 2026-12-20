"""Turns an uploaded image into a small contact photo."""

import io

from PIL import Image, ImageOps

from .i18n import t
from .vcard import InvalidInput

MAX_EDGE = 720
MAX_PIXELS = 30_000_000  # for PNG and WebP, each pixel needs up to 16 bytes of memory


def shrink(image: bytes) -> bytes:
    """JPEG, the right way up, 720 pixels at most, without the place and other details of the shot."""
    try:
        with Image.open(io.BytesIO(image), formats=["JPEG", "PNG", "WEBP"]) as opened:
            if opened.format != "JPEG" and opened.width * opened.height > MAX_PIXELS:
                raise Image.DecompressionBombError
            # Smaller first: a JPEG is then never in memory at its full size.
            opened.thumbnail((MAX_EDGE, MAX_EDGE))
            photo = ImageOps.exif_transpose(opened)
            flat = Image.new("RGB", photo.size, "white")
            photo = photo.convert("RGBA")
            flat.paste(photo, mask=photo.getchannel("A"))
    except Image.DecompressionBombError as error:
        raise InvalidInput(t("That photo has too many pixels. Save it as a smaller JPEG.")) from error
    except (OSError, SyntaxError, ValueError) as error:
        raise InvalidInput(t("That isn’t a readable photo. JPEG, PNG and WebP work.")) from error
    target = io.BytesIO()
    flat.save(target, "JPEG", quality=85)
    return target.getvalue()

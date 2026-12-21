"""Turns an image into a small contact photo."""

import io
import logging

from PIL import Image, ImageOps

from . import vcard
from .i18n import t
from .vcard import InvalidInput

log = logging.getLogger(__name__)
MAX_EDGE = 512
MAX_BYTES = 100_000  # about: the quality and then the size go down until it fits
MAX_PIXELS = 30_000_000  # for PNG and WebP, each pixel needs up to 16 bytes of memory
QUALITIES = (85, 75, 65, 55, 45)
SCALES = (1, 0.85, 0.7, 0.55, 0.4)


def shrink(image: bytes) -> bytes:
    """JPEG, the right way up, 512 pixels and about 100 kB at most, without the place and other details
    of the shot."""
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
    return _small_enough(flat)


def _small_enough(flat: Image.Image) -> bytes:
    for scale in SCALES:
        size = (max(1, round(flat.width * scale)), max(1, round(flat.height * scale)))
        picture = flat if scale == 1 else flat.resize(size, Image.Resampling.LANCZOS)
        for quality in QUALITIES:
            target = io.BytesIO()
            picture.save(target, "JPEG", quality=quality)
            if target.tell() <= MAX_BYTES:
                return target.getvalue()
    return target.getvalue()


def fitted(text: str) -> str:
    """A card from a device with a photo that is too big gets a smaller one. Devices are never refused:
    whatever can't be read stays as it is."""
    try:
        image = vcard.photo(vcard.parse(text))
        if not image:
            return text
        with Image.open(io.BytesIO(image)) as opened:
            if max(opened.size) <= MAX_EDGE and len(image) <= MAX_BYTES:
                return text
        return vcard.set_photo(text, shrink(image))
    except Exception:  # noqa: BLE001 - not an image, not a card, anything: the device's version stays
        log.info("The photo of a card from a device could not be made smaller")
        return text

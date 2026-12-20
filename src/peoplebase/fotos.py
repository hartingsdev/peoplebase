"""Macht aus einem hochgeladenen Bild ein kleines Kontaktfoto."""

import io

from PIL import Image, ImageOps

from .sprache import t
from .vcard import Ungueltig

KANTE = 720


def verkleinern(bild: bytes) -> bytes:
    """JPEG, richtig herum, höchstens 720 Pixel, ohne Ort und andere Angaben zur Aufnahme."""
    try:
        with Image.open(io.BytesIO(bild), formats=["JPEG", "PNG", "WEBP"]) as offen:
            foto = ImageOps.exif_transpose(offen)
            foto.thumbnail((KANTE, KANTE))
            farbig = Image.new("RGB", foto.size, "white")
            foto = foto.convert("RGBA")
            farbig.paste(foto, mask=foto.getchannel("A"))
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as fehler:
        raise Ungueltig(t("That isn’t a readable photo. JPEG, PNG and WebP work.")) from fehler
    ziel = io.BytesIO()
    farbig.save(ziel, "JPEG", quality=85)
    return ziel.getvalue()

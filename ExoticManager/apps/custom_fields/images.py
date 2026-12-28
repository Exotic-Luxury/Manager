from base64 import b64decode
from io import BytesIO
from typing import Any

from PIL import Image

FORMATS = {
    "data:image/png;base64": "PNG",
    "data:image/jpeg;base64": "JPEG",
    "data:image/gif;base64": "GIF",
    "data:image/webp;base64": "WEBP",
}


def validated_image_bytes(value: Any) -> bytes:
    """Limit decoder selection, size and dimensions before rendering stored images."""
    if not isinstance(value, str) or len(value) > 1_400_000:
        raise ValueError("Imagen inválida.")
    try:
        prefix, encoded = value.split(",", 1)
        image_format = FORMATS.get(prefix)
        if image_format is None:
            raise ValueError("Formato de imagen no autorizado.")
        raw = b64decode(encoded, validate=True)
        if len(raw) > 1_048_576:
            raise ValueError("Imagen demasiado grande.")
        with Image.open(BytesIO(raw), formats=[image_format]) as image:
            if image.width * image.height > 20_000_000:
                raise ValueError("Dimensiones de imagen no autorizadas.")
            image.verify()
        # verify() does not decode every supported format. Decode the bounded
        # image now so corrupted persisted bytes cannot fail later in the PDF.
        with Image.open(BytesIO(raw), formats=[image_format]) as image:
            image.load()
        return raw
    except (OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise ValueError("Imagen inválida.") from exc

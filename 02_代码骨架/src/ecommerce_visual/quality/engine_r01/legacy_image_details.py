"""Verbatim MAIN-GEN pure decoder extraction; provenance in delivery packet."""
from io import BytesIO
import warnings
from PIL import Image, ImageFile, UnidentifiedImageError


def _image_details(payload):
    if ImageFile.LOAD_TRUNCATED_IMAGES:
        raise ValueError("Strict image decoding requires LOAD_TRUNCATED_IMAGES=False")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(payload)) as image:
                fmt = image.format
                if fmt not in {"PNG", "JPEG"}:
                    raise ValueError("Only PNG/JPEG images are supported")
                image.verify()
            # verify() alone does not fully decode JPEG pixel data.
            with Image.open(BytesIO(payload)) as image:
                if (getattr(image, "n_frames", 1) != 1
                        or getattr(image, "is_animated", False)
                        or image.get_format_mimetype() == "image/apng"):
                    raise ValueError("Animated or multi-frame images are not supported")
                if image.getexif().get(274, 1) != 1:
                    raise ValueError("EXIF orientation must be absent or 1")
                image.load()
                size = image.size
    except (OSError, SyntaxError, UnidentifiedImageError,
            Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("Image is damaged, truncated or cannot be decoded") from exc
    if fmt == "JPEG" and not payload.endswith(b"\xff\xd9"):
        raise ValueError("JPEG is truncated or has an invalid end marker")
    if fmt == "PNG" and not payload.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"):
        raise ValueError("PNG is truncated or has an invalid end marker")
    return size, "image/png" if fmt == "PNG" else "image/jpeg"

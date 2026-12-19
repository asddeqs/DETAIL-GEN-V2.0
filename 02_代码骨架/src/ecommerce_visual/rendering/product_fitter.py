"""Fit a pinned product photograph to a model with a single 2D similarity transform."""

from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from math import hypot, isfinite

from PIL import Image, ImageChops, ImageOps


Point = tuple[float, float]


class FitError(ValueError):
    """A local fitting rejection for the caller. It is independent of scheduler state."""


@dataclass(frozen=True)
class FitDispatch:
    work_order_id: str
    task_id: str
    run_id: str
    line: str
    slot: str


@dataclass(frozen=True)
class PinnedImage:
    data: bytes
    sha256: str


@dataclass(frozen=True)
class FitGeometry:
    """Coordinates refer to the full, orientation-corrected image."""

    image_sha256: str
    view: str
    region: str
    anchors: tuple[Point, Point, Point]
    mask: PinnedImage


@dataclass(frozen=True)
class ProductFitPhoto:
    product_id: str
    category: str
    photo: PinnedImage
    geometry: FitGeometry


@dataclass(frozen=True)
class FitPolicy:
    """Supplied by the host from the product's rules. Thresholds have no implicit defaults."""

    category: str
    region: str
    min_scale: float
    max_scale: float
    max_anchor_error_px: float
    max_outside_fraction: float


@dataclass(frozen=True)
class FitRequest:
    dispatch: FitDispatch
    product_id: str
    product: ProductFitPhoto
    model: PinnedImage
    model_geometry: FitGeometry
    policy: FitPolicy


@dataclass(frozen=True)
class FitTransform:
    """Map product to model coordinates by rotation, uniform scale and translation."""

    a: float
    b: float
    x: float
    y: float

    @property
    def scale(self):
        return hypot(self.a, self.b)

    def apply(self, point):
        x, y = point
        return self.a * x - self.b * y + self.x, self.b * x + self.a * y + self.y


@dataclass(frozen=True)
class FitResult:
    dispatch: FitDispatch
    product_id: str
    product_sha256: str
    model_sha256: str
    transform: FitTransform
    anchor_error_px: float
    outside_fraction: float
    png: bytes
    png_sha256: str


def _open_image(image, *, mask=False):
    if type(image.data) is not bytes or sha256(image.data).hexdigest() != image.sha256:
        raise FitError('Image bytes differ from the work order')
    try:
        formats = ('PNG',) if mask else ('PNG', 'JPEG', 'WEBP')
        with Image.open(BytesIO(image.data), formats=formats) as loaded:
            if getattr(loaded, 'n_frames', 1) != 1:
                raise FitError('Expected a single image')
            if mask:
                if loaded.mode != 'L' or loaded.getexif().get(274, 1) != 1:
                    raise FitError('Expected a grayscale PNG mask in corrected image coordinates')
                copy = loaded.copy()
                counts = copy.histogram()
                if sum(counts[1:255]) or not counts[255]:
                    raise FitError('Mask must be binary and contain a visible region')
                return copy
            return ImageOps.exif_transpose(loaded).convert('RGB')
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise FitError('Unable to read the pinned image') from exc


def _read_geometry(asset, geometry):
    if geometry.image_sha256 != asset.sha256:
        raise FitError('Mask and anchors belong to a different image')
    image = _open_image(asset)
    mask = _open_image(geometry.mask, mask=True)
    if mask.size != image.size:
        raise FitError('Mask dimensions differ from the image')
    points = geometry.anchors
    if type(points) is not tuple or len(points) != 3:
        raise FitError('Expected three ordered anchors')
    for point in points:
        if (type(point) is not tuple or len(point) != 2
                or any(type(value) not in (int, float) or not isfinite(value) for value in point)):
            raise FitError('Invalid anchor coordinates')
        x, y = point
        if not (0 <= x < image.width and 0 <= y < image.height and mask.getpixel((int(x), int(y)))):
            raise FitError('Anchor falls outside the allowed region')
    return image, mask


def _solve(source, target):
    # Use the first pair to align and the third, off-axis point to check width and handedness.
    first, second, third = source
    dx, dy = second[0] - first[0], second[1] - first[1]
    u = target[1][0] - target[0][0]
    v = target[1][1] - target[0][1]
    source_side = dx * (third[1] - first[1]) - dy * (third[0] - first[0])
    target_side = u * (target[2][1] - target[0][1]) - v * (target[2][0] - target[0][0])
    if source_side * target_side <= 0:
        raise FitError('Anchors are collinear or require mirroring')
    length = hypot(dx, dy)
    a = (u * (dx / length) + v * (dy / length)) / length
    b = (v * (dx / length) - u * (dy / length)) / length
    transform = FitTransform(a, b, target[0][0] - a * first[0] + b * first[1],
                            target[0][1] - b * first[0] - a * first[1])
    x, y = transform.apply(third)
    return transform, hypot(x - target[2][0], y - target[2][1])


def _transformed_layer(source, mask, transform, canvas):
    left, top, right, bottom = mask.getbbox()
    corners = (transform.apply(point) for point in
               ((left, top), (right, top), (left, bottom), (right, bottom)))
    if any(not (0 <= x <= canvas[0] and 0 <= y <= canvas[1]) for x, y in corners):
        raise FitError('The product would leave the image canvas')
    product = source.convert('RGBA')
    product.putalpha(mask)
    cutout = product.crop((left, top, right, bottom))
    # Downsample by the same power of two on both axes to suppress texture aliasing.
    factor = 1
    while (factor * 2 * transform.scale <= 0.5 and factor * 2 <= min(cutout.size)):
        factor *= 2
    if factor > 1:
        width, height = (factor * ((n + factor - 1) // factor) for n in cutout.size)
        padded = Image.new('RGBA', (width, height))
        padded.paste(cutout)
        cutout = padded.resize((width // factor, height // factor), Image.Resampling.LANCZOS)
    origin_x, origin_y = transform.apply((left, top))
    denominator = transform.scale ** 2 * factor
    a, b = transform.a / denominator, transform.b / denominator
    return cutout.transform(canvas, Image.Transform.AFFINE,
        (a, b, -a * origin_x - b * origin_y, -b, a, b * origin_x - a * origin_y),
        Image.Resampling.BICUBIC)


def _check_request(dispatch, request):
    if type(request) is not FitRequest or request.dispatch != dispatch:
        raise FitError('Task does not belong to the requested order, line or run')
    product, model, policy = request.product, request.model_geometry, request.policy
    if not request.product_id.strip() or product.product_id != request.product_id:
        raise FitError('Photo belongs to another product')
    if (not policy.category.strip() or product.category != policy.category or not policy.region.strip()
            or product.geometry.region != policy.region or model.region != policy.region
            or not product.geometry.view.strip() or product.geometry.view != model.view):
        raise FitError('Product category, body region or photo angle does not match')
    settings = (policy.min_scale, policy.max_scale, policy.max_anchor_error_px, policy.max_outside_fraction)
    if (any(type(value) not in (int, float) or not isfinite(value) for value in settings)
            or not 0 < policy.min_scale <= policy.max_scale
            or policy.max_anchor_error_px < 0 or not 0 <= policy.max_outside_fraction <= 1):
        raise FitError('Invalid fitting limits')


class ProductFitter:
    """Read an authorised work order and produce one local fitting result.

    The thread-safe host reader owns frozen work-order lookup and current asset
    permissions. It may reject a dispatch before returning its immutable inputs.
    Output allocation, retry policy and publishing belong to the caller.
    """

    def __init__(self, read_order: Callable[[FitDispatch], FitRequest]):
        self._read_order = read_order

    def fit(self, dispatch: FitDispatch) -> FitResult:
        if (type(dispatch) is not FitDispatch or dispatch.line not in ('MAIN', 'CAROUSEL', 'DETAIL')
                or any(type(value) is not str or not value.strip()
                       for value in (dispatch.work_order_id, dispatch.task_id, dispatch.run_id, dispatch.slot))):
            raise FitError('Expected a complete dispatch for one supported line')
        request = self._read_order(dispatch)
        _check_request(dispatch, request)
        product = request.product
        source, mask = _read_geometry(product.photo, product.geometry)
        model, allowed = _read_geometry(request.model, request.model_geometry)
        transform, error = _solve(product.geometry.anchors, request.model_geometry.anchors)
        policy = request.policy
        if not policy.min_scale <= transform.scale <= policy.max_scale or error > policy.max_anchor_error_px:
            raise FitError('Product cannot align to this pose without distortion')

        layer = _transformed_layer(source, mask, transform, model.size)
        visible = layer.getchannel('A').point(lambda value: 255 if value >= 128 else 0)
        pixels = visible.histogram()[255]
        if not pixels:
            raise FitError('No product remains visible at the fitted scale')
        outside = ImageChops.subtract(visible, allowed).histogram()[255] / pixels
        if outside > policy.max_outside_fraction:
            raise FitError('Product crosses the allowed body region')

        composite = Image.alpha_composite(model.convert('RGBA'), layer).convert('RGB')
        stream = BytesIO()
        composite.save(stream, format='PNG')
        png = stream.getvalue()
        return FitResult(dispatch, request.product_id, product.photo.sha256, request.model.sha256,
                         transform, error, outside, png, sha256(png).hexdigest())

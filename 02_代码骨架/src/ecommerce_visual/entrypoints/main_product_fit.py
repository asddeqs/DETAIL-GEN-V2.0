"""MAIN-01 local fitting entry: frozen order -> ProductFitter -> pinned template renderer."""
from hashlib import sha256
from io import BytesIO

from PIL import Image

from ecommerce_visual.rendering.product_fitter import FitError, ProductFitter


def render_main_fit(orders, dispatch, *, template_bytes, render):
    """Render one technical preview. Native production admission and publishing remain upstream."""
    if (dispatch.line, dispatch.slot) != ('MAIN', 'MAIN-01'):
        raise FitError('Expected MAIN-01 task')
    template_sha = sha256(template_bytes).hexdigest()
    orders.check_template(dispatch, template_sha)
    fit = ProductFitter(orders.read).fit(dispatch)
    # The host checks live permissions again immediately before and after local rendering.
    orders.read(dispatch)
    png = render(fit, template_bytes)
    orders.check_template(dispatch, template_sha)
    orders.read(dispatch)
    if type(png) is not bytes:
        raise FitError('Renderer did not return PNG bytes')
    with Image.open(BytesIO(png), formats=('PNG',)) as image:
        if image.n_frames != 1 or image.size != (800, 800):
            raise FitError('Unexpected MAIN canvas')
        image.verify()
    return fit, png

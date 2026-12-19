"""Project the locked color fields from a MAIN M07 review into CAROUSEL."""

from ecommerce_visual.entrypoints.main_color_style import lock_main_color_style


def lock_carousel_color_style(*, product_id, main_review, m07_bytes):
    """Use the host-selected MAIN review and its pinned M07 output."""
    return lock_main_color_style(product_id=product_id, main_review=main_review,
                                 m07_bytes=m07_bytes, error_prefix="CAROUSEL")

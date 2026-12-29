"""Allowed inheritance scopes for MAIN image references."""

ROLES = {
    "base": ("crop", "perspective"),
    "product": ("appearance", "structure", "color"),
    "model": ("identity", "clothing"),
    "action": ("pose", "limb_action"),
    "scene": ("environment", "objects"),
    "light": ("lighting", "tone"),
    "layout": ("position", "alignment"),
}

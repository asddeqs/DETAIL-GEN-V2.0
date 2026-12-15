"""Independent automatic file delivery candidate; no production integration."""
VERSION = "v2-auto-delivery-candidate/0.1.0"
from .core import prepare_delivery, commit_delivery, inspect_delivery
from .profiles import DeliveryProfile

"""Configurable QA core candidate. No usage or publication authorization."""
VERSION = "v2-qa-engine-candidate/0.1.0"
from .profiles import QAProfile, MAIN_QA_PROFILE, CAROUSEL_QA_PROFILE, SKU_QA_PROFILE, DETAIL_QA_PROFILE
from .core import run_qa, is_report_current, QAConfigError

"""Task-configured profile templates; no universal ecommerce pixel specification."""
from dataclasses import dataclass, field
from types import MappingProxyType

TECHNICAL = ("identity", "exists", "sha256", "format", "integrity", "dimensions",
             "aspect", "resolution", "filename", "directory", "input_unchanged")
VISUAL = ("product_structure", "product_color", "product_material", "product_details",
          "wear_position", "reference_consistency", "ocr", "copy_completeness", "typo",
          "logo_recognition", "logo_position", "text_region", "subject_occlusion", "blur", "deformation")
PRODUCT_RULES = frozenset(VISUAL[:6])
VISUAL_EXTENSIONS = ("person_quality", "scene_quality", "lighting_quality",
                     "copy_quality", "template_quality", "composition_quality")
RULES = TECHNICAL + VISUAL + VISUAL_EXTENSIONS + ("dpi", "declared_region_bounds", "quantity", "sequence", "asset_uniqueness", "report_persistence")
MODES = frozenset({"required", "optional", "warning", "blocking"})
CRITICAL = frozenset({"identity", "exists", "sha256", "integrity", "input_unchanged", "report_persistence"})


@dataclass(frozen=True)
class QAProfile:
    name: str
    production_line: str
    expected_slots: tuple = ()
    expected_size: tuple | None = None
    expected_width: int | None = None
    min_height: int | None = None
    max_height: int | None = None
    aspect_ratio: tuple | None = None
    ratio_tolerance: float = 0.0
    min_pixels: int | None = None
    min_dpi: float | None = None
    allowed_formats: tuple = ("PNG", "JPEG")
    filename_pattern: str | None = None
    delivery_root: str | None = None
    report_dir: str | None = None
    max_file_bytes: int = 32 * 1024 * 1024
    max_decode_pixels: int = 40_000_000
    regions: dict = field(default_factory=dict)
    modes: dict = field(default_factory=dict)
    detectors: dict = field(default_factory=dict)

    def __post_init__(self):
        for name in ("regions", "modes", "detectors"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))
        for name in ("expected_slots", "allowed_formats"):
            object.__setattr__(self, name, tuple(getattr(self, name)))

    def rule_modes(self):
        result = {x: "required" for x in TECHNICAL}
        result.update({x: "optional" for x in VISUAL})
        result.update({x: "optional" for x in VISUAL_EXTENSIONS if x in self.detectors or x in self.modes})
        result.update(product_structure="required", dpi="optional", declared_region_bounds="optional",
                      quantity="required", sequence="required", asset_uniqueness="required", report_persistence="required")
        if self.production_line == "DETAIL": result["aspect"] = "optional"
        result.update(self.modes)
        return result

    def descriptor(self):
        result = {k: getattr(self, k) for k in self.__dataclass_fields__ if k not in {"detectors", "modes", "regions"}}
        result["regions"] = dict(self.regions)
        result["modes"] = self.rule_modes()
        result["detectors"] = {name: dict(detector.descriptor) for name, detector in self.detectors.items()}
        return result


MAIN_QA_PROFILE = QAProfile("MAIN_QA_PROFILE", "MAIN")
CAROUSEL_QA_PROFILE = QAProfile("CAROUSEL_QA_PROFILE", "CAROUSEL")
SKU_QA_PROFILE = QAProfile("SKU_QA_PROFILE", "SKU")
DETAIL_QA_PROFILE = QAProfile("DETAIL_QA_PROFILE", "DETAIL")

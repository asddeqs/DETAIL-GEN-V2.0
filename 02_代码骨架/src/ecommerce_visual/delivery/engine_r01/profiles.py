"""Device-supplied roots and task-specific delivery configuration."""
from dataclasses import dataclass, field

DEFAULT_TEMPLATE = "{product_id}_{production_line}_{task_id}_{slot_id}_{sku_id}_{sequence:03d}_{version}{extension}"
TECHNICAL_RULES = ("identity", "exists", "sha256", "format", "integrity", "dimensions", "aspect", "resolution", "filename", "directory", "input_unchanged")


@dataclass(frozen=True)
class DeliveryProfile:
    delivery_root: str
    input_roots: tuple[str, ...]
    name: str = "AUTO_DELIVERY_R01"
    allow_warnings: bool = False
    naming_templates: dict = field(default_factory=lambda: {line: DEFAULT_TEMPLATE for line in ("MAIN", "CAROUSEL", "SKU", "DETAIL")})
    line_directories: dict = field(default_factory=lambda: {line: line for line in ("MAIN", "CAROUSEL", "SKU", "DETAIL")})
    sequence_directories: bool = True
    required_qa_rules: dict = field(default_factory=lambda: {line: tuple(x for x in TECHNICAL_RULES if line != "DETAIL" or x != "aspect") + ("product_structure",) for line in ("MAIN", "CAROUSEL", "SKU", "DETAIL")})
    accepted_qa_versions: tuple = ("v2-qa-engine-candidate/0.1.0",)
    image_extensions: tuple = (".png", ".jpg", ".jpeg")
    document_extensions: tuple = (".json", ".txt", ".md", ".pdf", ".csv", ".svg")
    max_file_bytes: int = 32 * 1024 * 1024
    max_total_bytes: int = 256 * 1024 * 1024
    max_metadata_bytes: int = 8 * 1024 * 1024
    max_files: int = 100

    def descriptor(self):
        return {key: getattr(self, key) for key in self.__dataclass_fields__}

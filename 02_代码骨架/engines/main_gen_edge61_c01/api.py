"""Public data interfaces for MAIN-GEN."""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class TemplateIdentity:
    """B-SPEC-03 section 6 identity; values do not establish approval."""

    logical_root: str  # Logical root label, not its physical binding.
    relative_path: str  # Full template path relative to that root, using '/'.
    template_version: str  # Explicit template version, not the spec version.
    template_sha256: str  # SHA-256 of the baseline SVG bytes, not an output.
    object_id: str  # Exact node ID within that template baseline.


@dataclass(frozen=True, slots=True)
class ImageFillResult:
    """Technical byte transfer result; does not grant asset or production approval."""

    svg_bytes: bytes
    template_identity: TemplateIdentity
    image_sha256: str
    svg_sha256: str


@dataclass(frozen=True, slots=True)
class FontSourceRef:
    logical_root: str
    relative_path: str


@dataclass(frozen=True, slots=True)
class FontBindingSource:
    asset_basis_ref: str
    object_binding_basis_ref: str


@dataclass(frozen=True, slots=True)
class FontBinding:
    font_object_id: str
    font_source_ref: FontSourceRef
    font_sha256: str
    family: str
    weight: int
    face: str
    face_index: int
    version: str
    trusted_source: FontBindingSource


@dataclass(frozen=True, slots=True)
class TextMeasurement:
    template_identity: TemplateIdentity
    advance: float
    bbox_preflight: tuple[float, float, float, float]
    allowed_box: tuple[float, float, float, float]
    font_sha256: str
    engine: str
    pillow_version: str
    freetype_version: str


@dataclass(frozen=True, slots=True)
class TextFillResult:
    svg_bytes: bytes
    template_identities: tuple[TemplateIdentity, ...]
    svg_sha256: str
    text_sha256_by_identity: tuple[tuple[TemplateIdentity, str], ...]
    font_bindings: tuple[tuple[TemplateIdentity, FontBinding], ...]
    measurements: tuple[TextMeasurement, ...]
    render_verified: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True)
class CompositionResult:
    """Verified in-memory combination, never rendering or production approval."""

    svg_bytes: bytes
    photo_identity: TemplateIdentity
    text_identities: tuple[TemplateIdentity, ...]
    image_sha256: str
    text_sha256_by_identity: tuple[tuple[TemplateIdentity, str], ...]
    font_bindings: tuple[tuple[TemplateIdentity, FontBinding], ...]
    measurements: tuple[TextMeasurement, ...]
    image_svg_sha256: str
    text_svg_sha256: str
    svg_sha256: str
    render_verified: bool = field(default=False, init=False)


@dataclass(frozen=True, slots=True)
class RenderProfile:
    profile_id: str
    driver_name: str
    driver_version: str
    browser_channel: str
    browser_executable: str
    browser_version: str
    browser_sha256: str
    width: int
    height: int
    device_scale_factor: float
    zoom: float
    locale: str
    timezone_id: str
    color_scheme: str
    reduced_motion: str
    headless: bool
    sandbox: bool
    network_policy: str
    resource_policy: str
    background_policy: str
    pixel_format: str
    boundary_policy: str
    collision_policy: str
    uncertainty_policy: str
    stable_epsilon_svg: float
    stable_consecutive_frames: int
    pre_post_epsilon_svg: float
    launch_timeout_ms: int
    document_timeout_ms: int
    resource_timeout_ms: int
    stability_timeout_ms: int
    screenshot_timeout_ms: int
    postcheck_timeout_ms: int
    total_timeout_ms: int
    cleanup_timeout_ms: int
    retry_count: int


@dataclass(frozen=True, slots=True)
class PlatformFontUsage:
    family_name: str
    postscript_name: str
    is_custom_font: bool
    glyph_count: int


@dataclass(frozen=True, slots=True)
class BrowserTextEvidence:
    identity: TemplateIdentity
    text_sha256: str
    font_sha256: str
    css_family: str
    css_weight: int
    bbox_svg: tuple[float, float, float, float]
    advance_svg: float
    allowed_box: tuple[float, float, float, float]
    platform_fonts: tuple[PlatformFontUsage, ...]


@dataclass(frozen=True, slots=True)
class BrowserFrameEvidence:
    dom_sha256: str
    text_evidence: tuple[BrowserTextEvidence, ...]
    photo_sha256: str
    photo_box_svg: tuple[float, float, float, float]
    photo_natural_size: tuple[int, int]
    root_screen_matrix: tuple[float, float, float, float, float, float]
    font_state_sha256: str
    image_state_sha256: str


@dataclass(frozen=True, slots=True)
class RenderedPngResult:
    composition: CompositionResult
    profile: RenderProfile
    profile_sha256: str
    png_bytes: bytes
    png_sha256: str
    width: int
    height: int
    browser_version_observed: str
    browser_sha256_observed: str
    driver_version_observed: str
    protocol_version: str
    os_version: str
    font_resource_sha256s: tuple[str, ...]
    font_license_sha256: str
    stable_frames: tuple[BrowserFrameEvidence, BrowserFrameEvidence]
    post_frame: BrowserFrameEvidence
    render_checks_verified: bool = field(default=True, init=False)
    visual_approved: bool = field(default=False, init=False)


class RenderExecutionError(RuntimeError):
    def __init__(self, stage: str, code: str, cleanup_errors: tuple[str, ...]):
        super().__init__(f"{stage}: {code}")
        self.stage = stage
        self.code = code
        self.cleanup_errors = cleanup_errors


from enum import Enum


@dataclass(frozen=True, slots=True)
class PngSaveResult:
    target_path: str
    byte_count: int
    memory_sha256: str
    disk_sha256: str
    format: str
    width: int
    height: int
    render_result: RenderedPngResult
    disk_verified: bool = field(default=True, init=False)


class PngPublicationState(str, Enum):
    NOT_PUBLISHED = "NOT_PUBLISHED"
    PUBLISHED_UNVERIFIED = "PUBLISHED_UNVERIFIED"
    PUBLICATION_UNKNOWN = "PUBLICATION_UNKNOWN"


@dataclass(frozen=True, slots=True)
class PngSaveFailureEvidence:
    requested_output_root: str
    requested_filename: str
    target_path: str | None
    expected_sha256: str | None
    actual_sha256: str | None
    publication_state: PngPublicationState
    stage: str
    target_exists: bool | None
    temporary_path: str | None
    temporary_exists: bool | None
    primary_error_type: str
    primary_error_message: str
    cleanup_error_summaries: tuple[str, ...]


class PngSaveError(RuntimeError):
    def __init__(self, evidence, original_error, cleanup_errors):
        super().__init__(f"{evidence.stage}: {evidence.primary_error_message}")
        self.evidence = evidence
        self.original_error = original_error
        self.cleanup_errors = cleanup_errors

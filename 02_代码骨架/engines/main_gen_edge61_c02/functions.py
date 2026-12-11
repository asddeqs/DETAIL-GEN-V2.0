"""Pure input validation for MAIN-GEN template identities."""

from pathlib import PurePosixPath, PureWindowsPath
import re

from api import TemplateIdentity


def validate_template_identity(identity: TemplateIdentity) -> None:
    """Validate B-SPEC-03 section 6 lexical requirements without file I/O.

    Raises TypeError for incompatible inputs and ValueError for invalid values.
    Does not normalize identity values or verify root approval, version binding,
    file bytes, path aliases across identities, or SVG node existence/type.
    """
    if not isinstance(identity, TemplateIdentity):
        raise TypeError("identity must be a TemplateIdentity")

    for field in (
        "logical_root", "relative_path", "template_version",
        "template_sha256", "object_id",
    ):
        value = getattr(identity, field)
        if not isinstance(value, str):
            raise TypeError(f"{field} must be a string")
        if not value.strip():
            raise ValueError(f"{field} must not be empty or whitespace-only")

    path = identity.relative_path
    if not PurePosixPath(path).parts:
        raise ValueError("relative_path must identify a template file, not the current directory")
    if PurePosixPath(path).is_absolute() or PureWindowsPath(path).anchor:
        raise ValueError("relative_path must be relative, without a drive or root")
    if "\\" in path:
        raise ValueError("relative_path must use '/' separators")
    if ".." in path.split("/"):
        raise ValueError("relative_path must not contain parent traversal '..'")

    if identity.template_version == "latest":
        raise ValueError("template_version must be explicit, not 'latest'")
    if re.fullmatch(r"[0-9a-fA-F]{64}", identity.template_sha256) is None:
        raise ValueError("template_sha256 must contain exactly 64 hexadecimal digits")


def create_composer(*, root_bindings, registered_identities, font_bindings,
                    approved_text_by_identity):
    """Bind trusted host configuration; this does not establish business approval.

    Snapshot all configuration once. Resource bytes, glyphs and actual SVG
    objects remain subject to the existing validators on every composition.
    Imports stay local because template_io imports the validator above.
    """
    from collections.abc import Collection, Mapping
    from copy import deepcopy
    from dataclasses import fields
    import os
    from pathlib import Path
    from types import MappingProxyType

    from api import FontBinding, FontBindingSource, FontSourceRef
    from modules.text_fill import FONT_FILES

    if not all(isinstance(m, Mapping) for m in
               (root_bindings, font_bindings, approved_text_by_identity)):
        raise TypeError("Root, font and approved text configurations must be mappings")
    if (not isinstance(registered_identities, Collection)
            or isinstance(registered_identities, (str, bytes, Mapping))):
        raise TypeError("Registration must be a collection of TemplateIdentity")

    def checked_identity(identity):
        if type(identity) is not TemplateIdentity:
            raise TypeError("Expected TemplateIdentity")
        validate_template_identity(identity)
        # Exclude mutable/custom string subclasses from the retained records.
        if any(type(getattr(identity, f.name)) is not str for f in fields(identity)):
            raise TypeError("Identity fields must be plain strings")
        return deepcopy(identity)

    roots = {}
    for label, value in dict(root_bindings).items():
        if type(label) is not str or not label.strip():
            raise TypeError("Root labels must be nonempty strings")
        path = os.fspath(value)
        if type(path) is not str:
            raise TypeError("Root paths must be text paths")
        if not Path(path).is_absolute():
            raise ValueError("Root paths must be absolute")
        roots[label] = path
    registry = tuple(checked_identity(i) for i in registered_identities)
    if not registry or len(set(registry)) != len(registry):
        raise ValueError("Registration must be nonempty and unique")
    if any(i.logical_root not in roots for i in registry):
        raise ValueError("Registered logical root is not bound")
    approved = {}
    for identity, text in dict(approved_text_by_identity).items():
        identity = checked_identity(identity)
        if identity not in registry:
            raise ValueError("Approved text identity is not registered")
        if type(text) is not str:
            raise TypeError("Approved copy must be plain str")
        if not text.strip():
            raise ValueError("Approved copy must not be empty")
        approved[identity] = text
    bindings = {}
    for identity, binding in dict(font_bindings).items():
        identity = checked_identity(identity)
        if (type(binding) is not FontBinding
                or type(binding.font_source_ref) is not FontSourceRef
                or type(binding.trusted_source) is not FontBindingSource):
            raise TypeError("Font bindings require immutable font source records")
        for record in (binding, binding.font_source_ref, binding.trusted_source):
            for f in fields(record):
                value = getattr(record, f.name)
                if f.name not in {"font_source_ref", "trusted_source", "weight", "face_index"}:
                    if type(value) is not str:
                        raise TypeError("Font metadata fields must be plain strings")
                    if not value.strip():
                        raise ValueError("Font metadata fields must not be empty")
        if type(binding.weight) is not int or type(binding.face_index) is not int:
            raise TypeError("Font weight and face_index must be integers")
        if binding.weight not in FONT_FILES:
            raise ValueError("Unsupported font weight")
        filename, face, name, digest = FONT_FILES[binding.weight]
        if (binding.font_object_id, binding.font_sha256, binding.family, binding.face,
                binding.face_index, binding.version, binding.font_source_ref) != (
                name, digest, "HarmonyOS Sans SC", face, 0, "Version 1.0",
                FontSourceRef("DETAIL_FONT_ROOT", filename)):
            raise ValueError("Font binding does not match the verified font contract")
        if binding.font_source_ref.logical_root not in roots:
            raise ValueError("Font logical root is not bound")
        bindings[identity] = deepcopy(binding)
    if not approved or set(bindings) != set(approved):
        raise ValueError("Font bindings and approved text must have the same nonempty identity set")
    roots, bindings, approved = (MappingProxyType(m) for m in (roots, bindings, approved))

    def template_key(identity):
        return (identity.logical_root, identity.relative_path,
                identity.template_version, identity.template_sha256)

    def compose(photo_identity, *, image_bytes, image_sha256, text_by_identity):
        from modules.template_io import load_template
        from modules.image_fill import fill_image
        from modules.text_fill import fill_text
        from modules.composition import merge_branches

        photo_identity = checked_identity(photo_identity)
        if photo_identity not in registry:
            raise ValueError("Photography identity is not registered")
        if not isinstance(text_by_identity, Mapping):
            raise TypeError("Request text must be a mapping")
        texts = {checked_identity(i): text for i, text in dict(text_by_identity).items()}
        if any(type(text) is not str for text in texts.values()):
            raise TypeError("Request copy must be plain str")
        key = template_key(photo_identity)
        expected = {i: text for i, text in approved.items() if template_key(i) == key}
        if not expected or texts != expected:
            raise ValueError("Request text must exactly match the configured template copy")
        selected_fonts = {i: bindings[i] for i in expected}
        baseline = load_template(photo_identity, root_bindings=roots,
                                 registered_identities=registry, expected_tag="image")
        image = fill_image(photo_identity, image_bytes=image_bytes, image_sha256=image_sha256,
                           root_bindings=roots, registered_identities=registry)
        text = fill_text(texts, font_bindings=selected_fonts, root_bindings=roots,
                         registered_identities=registry)
        return merge_branches(photo_identity, baseline_bytes=baseline,
                              image_result=image, text_result=text, image_bytes=image_bytes,
                              text_by_identity=texts, font_bindings=selected_fonts,
                              root_bindings=roots, registered_identities=registry)

    return compose


def create_png_pipeline(*, root_bindings, registered_identities, font_bindings,
                        approved_text_by_identity, profile, output_root, process_observer):
    """Bind trusted host configuration for synchronous compose/render/save.

    Technical configuration matching is not business or visual approval.
    Imports remain local to preserve template_io's existing import direction.
    """
    from copy import deepcopy
    from dataclasses import fields, is_dataclass
    import hashlib
    from pathlib import Path

    from api import RenderProfile, RenderedPngResult

    def immutable(value):
        if type(value) in (str, bytes, int, float, bool, type(None)):
            return
        if type(value) is tuple:
            for item in value:
                immutable(item)
            return
        if is_dataclass(value) and value.__dataclass_params__.frozen:
            for item in fields(value):
                immutable(getattr(value, item.name))
            return
        raise TypeError("Pipeline configuration and render evidence must be deeply immutable")

    if type(profile) is not RenderProfile:
        raise TypeError("Expected RenderProfile")
    immutable(profile)
    bound_profile = deepcopy(profile)
    if not isinstance(output_root, Path):
        raise TypeError("output_root must be Path")
    if not output_root.is_absolute():
        raise ValueError("output_root must be absolute")
    bound_root = Path(str(output_root))
    compose = create_composer(root_bindings=root_bindings,
                              registered_identities=registered_identities,
                              font_bindings=font_bindings,
                              approved_text_by_identity=approved_text_by_identity)

    def render_and_save(photo_identity, *, image_bytes, image_sha256,
                        text_by_identity, filename):
        from modules.browser_render import render_composition
        from modules.png_output import save_rendered_png

        composition = compose(photo_identity, image_bytes=image_bytes,
                              image_sha256=image_sha256, text_by_identity=text_by_identity)
        rendered = render_composition(composition, profile=bound_profile, process_observer=process_observer)
        if type(rendered) is not RenderedPngResult:
            raise TypeError("RENDER_HANDOFF_MISMATCH: expected RenderedPngResult")
        immutable(rendered)
        if (rendered.composition is not composition or rendered.profile != bound_profile
                or rendered.render_checks_verified is not True
                or composition.render_verified is not False
                or type(rendered.png_bytes) is not bytes
                or hashlib.sha256(rendered.png_bytes).hexdigest() != rendered.png_sha256
                or type(rendered.width) is not int or type(rendered.height) is not int
                or rendered.width <= 0 or rendered.height <= 0):
            raise ValueError("RENDER_HANDOFF_MISMATCH")
        # B owns all file publication and post-publication verification. Do not
        # add fallible postprocessing or replace its result/exception objects.
        return save_rendered_png(rendered, output_root=bound_root, filename=filename)

    return render_and_save

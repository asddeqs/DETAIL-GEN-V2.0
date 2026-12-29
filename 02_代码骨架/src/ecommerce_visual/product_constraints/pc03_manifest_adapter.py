"""Adapt actual PC03 observations into the independent constraint manifest."""
import os
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from ecommerce_visual.product_constraints.work_order_manifest import generate_work_order_constraint_manifest
from ecommerce_visual.repositories.product.sku_source import canonical, require



def _save(manifest, directory):
    directory = Path(directory)
    require(directory.is_absolute(), "MANIFEST_DIRECTORY_INVALID", "manifest", "Use an explicit absolute directory")
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / (manifest.manifest_id + ".json")
    with NamedTemporaryFile(dir=directory, suffix=".tmp", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(manifest.payload)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        try:
            if os.name == "nt":
                os.rename(temporary, target)
            else:
                os.link(temporary, target)
        except FileExistsError:
            require(target.read_bytes() == manifest.payload, "MANIFEST_SAVE_CONFLICT", "manifest", "Existing manifest differs")
        require(target.read_bytes() == manifest.payload, "MANIFEST_SAVE_CHANGED", "manifest", "Saved bytes differ")
        return str(target.resolve())
    finally:
        temporary.unlink(missing_ok=True)


def record_pc03_manifest(admission, checks, arguments, *, manifest_dir=None):
    """Record actual check results without re-running checks or granting approval."""
    order = admission.get("checked_work_order")
    if order is None or admission.get("content_binding") is None:
        return dict(status="NOT_CREATED", reason="PC03_WORK_ORDER_EVIDENCE_UNAVAILABLE")
    if order["production_line"] == "DETAIL":
        return dict(status="NOT_APPLICABLE", reason="DETAIL_MANIFEST_OUT_OF_SCOPE")

    prior = checks["prior"]
    product = prior["product_identity"]
    visual = prior["visual"]
    if visual is not None:
        visual = dict(visual, visual_plan_digest=prior["visual_plan_digest"])
    prompt = checks["prompt"]
    submitted = arguments.get("compiled_result")
    submitted_text = submitted.get("compiled_prompt") if type(submitted) is dict else None
    compiled = dict(text=submitted_text, sha256=sha256(submitted_text.encode("utf-8")).hexdigest()) if (
        type(submitted_text) is str and submitted_text.strip()) else None
    if prompt is not None:
        # Retain the actual check result and the submitted digest separately.
        prompt = dict(prompt, submitted_compiled_sha256=submitted.get("compiled_prompt_sha256")
                      if type(submitted) is dict else None,
                      submitted_request_sha256=sha256(canonical(arguments["reviewed_request"])).hexdigest()
                      if arguments.get("reviewed_request") is not None else None,
                      submitted_prepared_request_sha256=sha256(canonical(arguments["prepared_request"])).hexdigest()
                      if arguments.get("prepared_request") is not None else None)
    manifest = generate_work_order_constraint_manifest(
        work_order=order, content_binding=admission["content_binding"],
        product_plan=dict(task_type=arguments["task_type"], proposal=arguments["proposal"],
                          variations=arguments.get("variations")),
        visual_plan=arguments["work_order_visual_plan"],
        reviewed_prompt_request=arguments.get("reviewed_request"), compiled_prompt=compiled,
        evidence=dict(product=product, visual=visual, prompt=prompt, admission=admission))
    return dict(status="CREATED", reference=manifest.reference(), manifest=manifest.read(),
                path=_save(manifest, manifest_dir) if manifest_dir is not None else None)


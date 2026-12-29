"""Import an external Codex preview into its intake Run without issuing a signoff."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from PIL import Image

from ecommerce_visual.entrypoints.local_asset_lookup import _read
from ecommerce_visual.entrypoints.local_product_catalog import _write
from ecommerce_visual.execution.image_generation.recovery import _exclusive_run
from ecommerce_visual.production.candidates.mcs_identity import TaskError
from ecommerce_visual.repositories.product.sku_source import canonical


def receive_preview(*, intake_ref, run_id, prompt_sha256, submitted_prompt, output_path, output_sha256):
    """Verify both chains and keep one immutable original per Run. Manual preview only."""
    record = _read(intake_ref)
    order = _read(record["order"])
    tasks = [task["identity"] for child in order["child_orders"] for task in child["tasks"]
             if task["identity"]["run_id"] == run_id]
    rows = [r for r in record["prompt_drafts"]["slots"] if r["run_id"] == run_id]
    if len(tasks) != 1 or len(rows) != 1 or rows[0]["status"] != "DRAFT":
        raise TaskError("PREVIEW_DRAFT_REQUIRED",run_id)
    row = rows[0]
    draft = _read(row["receipt"])
    result = draft["compiler_result"]
    proposal = _read(row["proposal"])
    if (proposal["work_order"]["run_id"] != run_id or draft["proposal"] != row["proposal"]
            or result["task_id"] != tasks[0]["task_id"] or row["slot"] != tasks[0]["slot"]
            or result["compile_status"] != "PASS" or result["compiled_prompt_sha256"] != prompt_sha256
            or row["prompt"]["sha256"] != prompt_sha256
            or sha256(result["compiled_prompt"].encode()).hexdigest() != prompt_sha256
            or not submitted_prompt.strip()):
        raise TaskError("PREVIEW_BINDING_MISMATCH",run_id)
    data = Path(output_path).read_bytes()
    if sha256(data).hexdigest() != output_sha256:
        raise TaskError("PREVIEW_FILE_CHANGED",run_id)
    with Image.open(BytesIO(data),formats=["PNG"]) as image:
        if image.n_frames != 1:
            raise TaskError("PREVIEW_STILL_REQUIRED",run_id)
        image.load()
        size = list(image.size)
    root = Path(intake_ref["path"]).resolve().parent / "previews"
    with _exclusive_run(root):
        key = sha256(run_id.encode()).hexdigest()[:24]
        receipt = root / (key + ".json")
        target = root / (key + ".png")
        doc = dict(status="LOCAL_PREVIEW_RECEIVED",identity=tasks[0],order_id=order["order_id"],
                   intake_sha256=intake_ref["sha256"],draft_sha256=prompt_sha256,
                   submitted_prompt=submitted_prompt,submitted_sha256=sha256(submitted_prompt.encode()).hexdigest(),
                   references=proposal["evidence"],output=target.name,output_sha256=output_sha256,size=size,
                   missing=row["missing"],qa="PENDING_REVIEW",local_release=False,commercial_release=False)
        if receipt.exists() and receipt.read_bytes()!=canonical(doc):
            raise TaskError("PREVIEW_RUN_OCCUPIED",run_id)
        for other in root.glob("*.json"):
            if other!=receipt and sha256(other.with_suffix(".png").read_bytes()).hexdigest()==output_sha256:
                raise TaskError("PREVIEW_DUPLICATE",run_id)
        _write(target,data)
        return dict(path=str(receipt),sha256=_write(receipt,canonical(doc)),output_path=str(target))

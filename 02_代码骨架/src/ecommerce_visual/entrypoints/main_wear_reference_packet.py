"""Read-only MAIN wear-reference packet for the Codex planning host."""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path

from PIL import Image

from ecommerce_visual.production.candidates.mcs_identity import TaskError, TaskIdentity, freeze_candidate
from ecommerce_visual.production.main.reference_roles import ROLES


@dataclass(frozen=True)
class WearReference:
    asset_id: str
    version: str
    sha256: str
    role: str
    inherit: tuple[str, ...]
    product_id: str
    path: Path


def prepare_wear_reference_packet(*, identity, read_references, facts, template_ref):
    """Collect current admitted references, without compiling or dispatching an ImageGen call.

    The caller's existing Registry/character/approval readers supply the references.
    A missing product fact review is retained as a blocker, never replaced by a guess.
    """
    if type(identity) is not TaskIdentity or (identity.module, identity.slot) != ('MAIN', 'MAIN-01'):
        raise TaskError('REFERENCE_SCOPE', 'Expected MAIN-01 identity')
    task = dict(product_id=identity.product_id, task_id=identity.task_id, run_id=identity.run_id,
                production_line=identity.module, image_slot_id=identity.slot, sku_id=identity.sku_id)
    if facts.get('task') != task:
        raise TaskError('TASK_DRIFT', 'Product facts belong to another task')
    if (type(template_ref) is not dict or set(template_ref) != {'resource_id', 'version', 'sha256'}
            or not all(type(v) is str and v.strip() for v in template_ref.values())
            or len(template_ref['sha256']) != 64
            or any(c not in '0123456789abcdef' for c in template_ref['sha256'])):
        raise TaskError('TEMPLATE_BINDINGS', 'Expected a pinned MAIN template')
    refs, files, versions = [], {}, {}
    for ref in read_references(identity):
        if (not isinstance(ref, WearReference) or ref.product_id != identity.product_id
                or ref.role not in ('product', 'model', 'light')
                or not ref.inherit or len(set(ref.inherit)) != len(ref.inherit)
                or not set(ref.inherit) <= set(ROLES[ref.role])
                or not ref.asset_id or not ref.version or ref.asset_id in files):
            raise TaskError('REFERENCE_SCOPE', 'Wrong product, duplicate reference or unsupported use')
        path = ref.path.resolve(strict=True)
        data = path.read_bytes()
        if sha256(data).hexdigest() != ref.sha256:
            raise TaskError('SOURCE_CHANGED', 'Reference bytes changed')
        with Image.open(BytesIO(data), formats=('PNG', 'JPEG', 'WEBP')) as image:
            if getattr(image, 'n_frames', 1) != 1:
                raise TaskError('REFERENCE_SCOPE', 'Expected a single reference image')
            image.verify()
        refs.append(dict(asset_id=ref.asset_id, role=ref.role, inherit=list(ref.inherit), sha256=ref.sha256))
        versions[ref.asset_id] = ref.version
        files[ref.asset_id] = str(path)
    if {row['role'] for row in refs} != {'product', 'model', 'light'}:
        raise TaskError('REFERENCE_SCOPE', 'Product, character and lighting references are required')
    if sum(row['role'] == 'model' for row in refs) != 1:
        raise TaskError('REFERENCE_SCOPE', 'Expected one shared character')
    blockers = list(facts.get('blockers', []))
    if facts.get('status') != 'M02_PRODUCT_FACTS_ACCEPTED_CANDIDATE' and not blockers:
        blockers.append({'code': 'PRODUCT_FACT_REVIEW_REQUIRED'})
    frozen = freeze_candidate(identity, dict(reference_rules=refs, reference_versions=versions,
        product_fact_result=facts, template_ref=template_ref, scope='READ_ONLY_WEAR_REFERENCE',
        generation_authorized=False))
    return dict(status='REFERENCES_READY', frozen=frozen, local_files=files, blockers=blockers,
                generation_authorized=False)

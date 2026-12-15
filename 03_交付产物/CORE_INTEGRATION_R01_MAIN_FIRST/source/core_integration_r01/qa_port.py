from dataclasses import replace
from pathlib import Path
from ecommerce_visual.quality.engine_r01 import run_qa, is_report_current, MAIN_QA_PROFILE
from .task_run_port import identity, require, digest, sha, verify


def assess(t, packet, frozen, receipt, path, report_dir, technical_only):
    verify(t,packet,frozen,receipt)
    record=dict(product_id=t['product_id'],facts=packet['product']['verified_facts'])
    ctx=dict(**identity(t),slot_id=t['image_slot_id'],generation_receipt=receipt,
             expected_visual_snapshot=packet['visual']['snapshot_sha256'],
             expected_prompt_ref=packet['prompt']['prompt_sha256'],
             expected_template_ref=packet['template']['template_sha256'],
             facts=dict(record=record,record_sha256=digest(record),
                        source_ref=packet['product']['snapshot_sha256'],approval_ref=t['authorization_ref']))
    items=[dict(asset_id='SYNTH-OUT',slot_id=t['image_slot_id'],product_id=t['product_id'],
                image_path=str(path),expected_sha256=receipt['output_sha256'])]
    profile=replace(MAIN_QA_PROFILE,expected_slots=(t['image_slot_id'],),
        expected_size=tuple(receipt['output_dimensions']),allowed_formats=('PNG',),
        min_pixels=1,filename_pattern=r'MAIN-01\.png',delivery_root=str(path.parent),
        report_dir=str(report_dir),modes={'product_structure':'optional'} if technical_only else {})
    report=run_qa(ctx,items,profile)
    states={x['rule_id']:x['status'] for x in report['assets'][0]['rule_results']}
    unsupported=[x for x,state in states.items() if state=='NOT_CHECKED']
    check=dict(**identity(t),qa_id=report['report_sha256'],output_sha256=report['input_sha256'],
        product_fact_result='NOT_SUPPORTED',visual_result='NOT_SUPPORTED',
        geometry_result=states['dimensions'],file_integrity_result=states['integrity'],
        diagnostics=unsupported,qa_status=report['overall_status'],qa_evidence_sha256=report['report_sha256'],
        qa_scope='SYNTHETIC_FILE_ONLY' if technical_only else 'MAIN_DEFAULT',
        production_status='BLOCKED',frozen_sha256=frozen.sha256)
    return check,(report,ctx,items,profile)


def recheck(t,packet,frozen,receipt,qa,binding):
    verify(t,packet,frozen,receipt)
    report,ctx,items,profile=binding
    require(identity(qa)==identity(ctx)==identity(t) and ctx['generation_receipt']==receipt
            and qa['frozen_sha256']==frozen.sha256 and qa['qa_id']==qa['qa_evidence_sha256']==report['report_sha256']
            and qa['output_sha256']==receipt['output_sha256']==sha(Path(items[0]['image_path']).read_bytes())
            and qa['qa_status']==report['overall_status']=='PASS'
            and is_report_current(report,ctx,items,profile),'QA_STALE_OR_FAILED')

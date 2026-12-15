"""Shape checks only. Historical factory and returned callable are never loaded."""
from inspect import signature
from pathlib import Path
from .task_run_port import verify, identity, sha, require, MODE


def synthetic_handoff(t, packet, frozen, image, fixture):
    verify(t,packet,frozen)
    m=packet['template']
    p=packet['prompt']
    require(p['compile_status']=='PASS' and p['prompt_sha256']==sha(p['compiled_prompt'].encode()),
            'PROMPT_NOT_COMPILED')
    require(sha(image)==packet['asset']['asset_sha256']==m['image_bindings'][0]['sha256'],'INPUT_IMAGE')
    require(fixture.mode==MODE and not fixture.path.exists(),'NO_OVERWRITE')
    photo,title=m['object_identities']
    texts={title['object_id']:p['native']['slot_inputs']['SLOT-COPY_LAYOUT_CONSTRAINT']
           ['exchange']['slot_payload']['headline']}
    factory=dict(root_bindings=fixture.roots,registered_identities=m['object_identities'],
                 font_bindings=m['font_bindings'],approved_text_by_identity=texts,
                 profile=fixture.profile,output_root=fixture.path.parent)
    signature(fixture.create_png_pipeline).bind(**factory)
    consume=fixture.create_png_pipeline(**factory)
    result=consume(photo['object_id'],image_bytes=image,image_sha256=sha(image),
                   text_by_identity=texts,filename=fixture.path.name)
    require(result['status']!='UNKNOWN_EXECUTION','UNKNOWN_EXECUTION')
    require(result['status']=='SYNTHETIC_OUTPUT' and result['engine']=='CONTRACT_FIXTURE'
            and result['output_ref']==fixture.path.name and result['output_dimensions']==
            [m['canvas_width'],m['canvas_height']],'ENGINE_RECEIPT')
    verify(t,packet,frozen,result)
    require(sha(fixture.path.read_bytes())==result['output_sha256'],'OUTPUT_SHA')
    return result

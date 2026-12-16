"""Offline designed graph/resource handoff. No binary, no host qualification claim."""
import hashlib,json,zipfile
from pathlib import Path
from .studio_visual import validate_layout
from .studio_instant_vst3 import graph_contract
from .visual_layout_abi import encode_layout,ABI,RESOURCE

def export_candidate(session,layout,destination):
    doc=validate_layout(layout,session)
    m,spec,pack=graph_contract(session)
    resource=encode_layout(doc,m,session.spec['product_uuid'])
    if len(pack)<96 or pack[:8] not in (b'SKFGPK01',b'SKFGSG01',b'SKFGUP01') or pack[16:32]!=resource[48:64] or pack[64:96]!=resource[16:48]:raise ValueError('Layout does not match exported native graph')
    data={'instant.skellgraph':pack,RESOURCE:resource,'visual-layout.json':json.dumps(doc,indent=2,allow_nan=False).encode(),'generated-contract.json':json.dumps(m,indent=2,allow_nan=False).encode(),'studio.forgepreset':session.preset()}
    report={'schema':1,'layout_abi':resource[:8].decode('ascii'),'status':'layout resource candidate, not a VST3','native_capture':'NOT_RUN','validator':'NOT_RUN','files':{k:hashlib.sha256(v).hexdigest() for k,v in data.items()}}
    dest=Path(destination)
    with zipfile.ZipFile(dest,'x',zipfile.ZIP_DEFLATED) as z:
        for k,v in data.items():z.writestr(k,v)
        z.writestr('qualification.json',json.dumps(report,indent=2))
    with zipfile.ZipFile(dest) as z:
        if z.testzip() or any(z.read(k)!=v for k,v in data.items()):raise RuntimeError('Candidate verification failed')
    return report

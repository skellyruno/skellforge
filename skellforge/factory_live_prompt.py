"""Named text-to-hybrid project compiler. Strict grammar; never drops requirements."""
from __future__ import annotations
import argparse
import json
import re
from pathlib import Path
from .factory_identity import canonical_uuid
from .factory_v2 import token
from .factory_hybrid_host import generate
from .factory_live import CONTROLS
from .factory_core_chain import COMPONENTS, FIXED

# Human-readable effect names and explicit architecture selection.
ALIASES={'pitch correction':'pitch','tune':'pitch','bell eq':'bell-eq','eq':'bell-eq',
         'compression':'compressor','color':'saturation','echo':'delay','room':'reverb',
         'low shelf':'low-shelf','high shelf':'high-shelf'}
DEFAULT_ORIGINAL={'bell-eq':'tpt','compressor':'peak','saturation':'adaa'}
NUM=r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)'
def parse(text,product,variant='live-dev'):
    if not isinstance(text,str) or len(text)>8192:raise ValueError('Invalid prompt length')
    m=re.fullmatch(r'(?:build|create|make)\s+(?:an?\s+)?(?:stereo\s+)?(?:vocal suite|effect chain|plugin)\s*:\s*(.+)',text.strip(),re.I|re.S)
    if not m:raise ValueError('Expected: Build a vocal suite: name = effect (parameter value); ...')
    nodes=[]
    for part in m[1].rstrip('.').split(';'):
        item=re.fullmatch(r'\s*([a-z][a-z0-9_-]{0,63})\s*=\s*([a-z][a-z -]*?)(?:\s*\(([^()]*)\))?\s*',part,re.I)
        if not item:raise ValueError('Unsupported stage: '+part)
        name=token(item[1].lower());label=item[2].lower().strip()
        kind=ALIASES.get(label,label)
        if kind in DEFAULT_ORIGINAL:
            candidate=DEFAULT_ORIGINAL[kind];origin='original-live';fields=CONTROLS[kind,candidate]
        elif kind in COMPONENTS:
            origin='reuse';fields=COMPONENTS[kind]
        else:raise ValueError('Unsupported effect: '+kind)
        vals={}
        for field in (item[3] or '').split(','):
            if not field.strip():continue
            mm=re.fullmatch(r'\s*([a-z]+)\s*(?:=\s*)?('+NUM+r')\s*(khz|hz|db|ms|s|%|x)?\s*',field,re.I)
            if not mm:raise ValueError('Unsupported parameter: '+field)
            k=mm[1].lower();v=float(mm[2]);unit=(mm[3] or '').lower()
            if k not in fields or k in vals:raise ValueError('Unknown/duplicate control: '+k)
            lo,hi,_,expected=fields[k]
            if unit=='khz' and expected=='Hz':v*=1000
            elif unit=='%' and expected=='ratio':v/=100
            elif unit and unit!=expected.lower():raise ValueError('Incorrect units for '+k)
            if not lo<=v<=hi:raise ValueError('Out of range: '+k)
            vals[k]=v
        node={'id':name,'source':origin,'kind':kind,'values':vals}
        if origin=='original-live':node['candidate']=candidate
        nodes.append(node)
    return {'schema':1,'product_uuid':canonical_uuid(product),'variant':token(variant),'chain':nodes}

def compile_prompt(text,product,variant='live-dev'):
    spec=parse(text,product,variant)
    files,m=generate(spec)
    # Native editor consumes this design contract in a subsequent adapter.
    # One module per effect, compact controls, explicit labels and units.
    groups=[]
    for stage in spec['chain']:
        prefix=stage['id']+'--'
        params=[{'id':p['id'],'label':p['key'][len(prefix):].replace('-',' ').title(),
                 'unit':p['unit'],'control':'knob','default':p['normalized_default']}
                for p in m['parameters'] if p['key'].startswith(prefix)]
        groups.append({'id':stage['id'],'family':stage['kind'],'source':stage['source'],
                       'columns':min(4,len(params)),'controls':params})
    m['editor_contract']={'schema':1,'style':'hardware-modular','module_order':groups,'native_render_verified':False}
    return files,m,spec

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prompt',required=True);p.add_argument('--product',required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    try:
        files,m,spec=compile_prompt(a.prompt,a.product)
        a.out.mkdir()
        for name,s in files.items():(a.out/name).write_text(s,encoding='utf-8',newline='\n')
        for name,obj in [('manifest.json',m),('project.json',spec)]:
            (a.out/name).write_text(json.dumps(obj,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    except (ValueError,TypeError,KeyError,OSError) as e:p.error(str(e))
    return 0
if __name__=='__main__':raise SystemExit(main())

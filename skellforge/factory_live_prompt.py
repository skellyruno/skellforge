"""Named text-to-hybrid project compiler. Strict grammar; never drops requirements."""
from __future__ import annotations
import argparse
import json
import re
import uuid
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
VOCAL_RECIPE=('Build a vocal suite: tune = pitch correction (speed 15 ms); '
              'presence = bell eq (frequency 2.5 kHz, gain 2.5 dB, q .8x); '
              'dynamics = compressor (threshold -24 dB, ratio 4x); '
              'color = saturation (drive 1.7x); ensemble = chorus (mix 15%); '
              'echo = delay (time 120 ms, mix 12%); space = reverb (decay 1.5 s, mix 18%)')
def parse(text,product,variant='live-dev'):
    if not isinstance(text,str) or len(text)>8192:raise ValueError('Invalid prompt length')
    text=text.strip()
    if re.fullmatch(r'(?:build|create|make)\s+(?:a\s+)?(?:stereo\s+)?vocal suite[.!]?',text,re.I):
        text=VOCAL_RECIPE
    m=re.fullmatch(r'(?:build|create|make)\s+(?:an?\s+)?(?:stereo\s+)?(?:vocal suite|effect chain|plugin)\s*(?::|\s+with\s+)\s*(.+)',text,re.I|re.S)
    if not m:raise ValueError('Expected: Build a vocal suite: name = effect (parameter value); ...')
    nodes=[];seen=set()
    # Split delimiters only outside parameter lists. No ignored trailing prose.
    parts=re.split(r';|,(?![^()]*\))|\s+and\s+(?![^()]*\))',m[1].rstrip('.'),flags=re.I)
    for part in parts:
        item=re.fullmatch(r'\s*(?:([a-z][a-z0-9_-]{0,63})\s*=\s*)?([a-z][a-z -]*?)(?:\s*\(([^()]*)\))?\s*',part,re.I)
        if not item:raise ValueError('Unsupported stage: '+part)
        label=item[2].lower().strip()
        kind=ALIASES.get(label,label)
        if item[1]:
            name=token(item[1].lower())
        else:
            name=token(kind);i=2
            while name in seen:
                name=token(kind+'-'+str(i));i+=1
        if name in seen:raise ValueError('Duplicate stage: '+name)
        seen.add(name)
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
    p.add_argument('--prompt',required=True);p.add_argument('--product',help='Existing product UUID; omit only when creating a new identity');p.add_argument('--out',type=Path,required=True)
    a=p.parse_args()
    try:
        files,m,spec=compile_prompt(a.prompt,a.product or str(uuid.uuid4()))
        a.out.mkdir()
        for name,s in files.items():(a.out/name).write_text(s,encoding='utf-8',newline='\n')
        for name,obj in [('manifest.json',m),('project.json',spec)]:
            (a.out/name).write_text(json.dumps(obj,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    except (ValueError,TypeError,KeyError,OSError) as e:p.error(str(e))
    return 0
if __name__=='__main__':raise SystemExit(main())

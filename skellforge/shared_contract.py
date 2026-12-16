"""Versioned common visual/semantic contract, restricted asset profile and scalar f64.
Never executes imported source. Preview values are not automatically DSP bindings.
"""
from __future__ import annotations
import argparse, copy, hashlib, json, math, re
from pathlib import Path
from . import quick4_asset_preview as qp
from .semantic_ir import analyze, evaluate
from .studio_zip_import import inspect_zip, archive_sha, structural_graph
SCHEMA='skell.shared-software/1'
MAX_DOCUMENT=4*1024*1024

def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode('ascii')
def sha(value):return hashlib.sha256(canonical(value)).hexdigest()
def _build(path):
    p=inspect_zip(path);names,parts=qp.read_zip(p.path);cfg=qp.load_json(parts[0]);_,preview=qp.composite(cfg,*parts[1:]);sem=analyze(p);graph=structural_graph(p)
    params=[]
    for v in cfg['parameters']:
        toggle=v.get('toggle') is True;lo=0. if toggle else float(v.get('min',0));hi=1. if toggle else float(v.get('max',1));default=float(v.get('default',0 if toggle else lo))
        qp.number(default,lo,hi)
        params.append({'id':v['id'],'kind':'toggle' if toggle else 'scalar','min':lo,'max':hi,'default':default,'preview_only':True})
    functions=[]
    for f in sem['functions']:
        ident='fn:'+sha([f['path'],f['name'],f['line']])[:24]
        functions.append({'id':ident,**f})
    core={'schema':SCHEMA,'source_sha256':p.digest,'assets':dict(zip(names,map(qp.digest,parts))), 'parameters':params,'visual':{'profile':preview['profile'],'config':cfg,'dimensions':preview['dimensions']},'semantic':{'functions':functions,'unsupported':sem['unsupported'],'partial':sem['partial']},'structure':graph,'binding_policy':'explicit-only; preview IDs do not establish DSP dataflow'}
    if archive_sha(p.path)!=p.digest:raise ValueError('Source changed during contract construction')
    return {'core':core,'core_sha256':sha(core),'preview_values':{},'execution':None}

def build(path):return _build(path)

def validate(document,path):
    if not isinstance(document,dict) or set(document)!= {'core','core_sha256','preview_values','execution'}:raise ValueError('Unsupported contract fields')
    if len(canonical(document))>MAX_DOCUMENT:raise ValueError('Contract exceeds budget')
    actual=_build(path)
    if document['core_sha256']!=actual['core_sha256'] or canonical(document['core'])!=canonical(actual['core']):raise ValueError('Source/core mismatch; rebuild contract from original ZIP')
    _values(document);_execution(document)
    return document

def _values(doc):
    params={p['id']:p for p in doc['core']['parameters']};values=doc['preview_values']
    if not isinstance(values,dict) or set(values)-set(params):raise ValueError('Unknown preview parameter')
    for k,v in values.items():
        p=params[k];qp.number(v,p['min'],p['max'])
        if p['kind']=='toggle' and v not in (0,1):raise ValueError('Invalid toggle')
    return values

def _execution(doc):
    plan=doc['execution']
    if plan is None:return None
    if not isinstance(plan,dict) or set(plan)!= {'function_id','inputs'}:raise ValueError('Invalid explicit execution plan')
    fs=[f for f in doc['core']['semantic']['functions'] if f['id']==plan['function_id']]
    if len(fs)!=1:raise ValueError('Unknown function')
    ir=fs[0]['ir'];bindings=plan['inputs'];params={p['id'] for p in doc['core']['parameters']}
    if not isinstance(bindings,list) or len(bindings)!=len(ir['inputs']):raise ValueError('Every input must be bound explicitly in source order')
    if sum(b=={'kind':'sample'} for b in bindings)!=1:raise ValueError('Reference execution requires exactly one sample input')
    for b in bindings:
        if b=={'kind':'sample'}:continue
        if not isinstance(b,dict) or set(b)!= {'kind','id'} or b['kind']!='parameter' or b['id'] not in params:raise ValueError('Unknown explicit binding')
    return fs[0],bindings

def edit_preview(document,path,values):
    validate(document,path);out=copy.deepcopy(document);out['preview_values'].update(values);_values(out);return out

def bind(document,path,function_id,inputs):
    validate(document,path);out=copy.deepcopy(document);out['execution']={'function_id':function_id,'inputs':copy.deepcopy(inputs)};_execution(out);return out

def render(document,path):
    validate(document,path);raw,report=qp.render_zip(path,_values(document))
    if report['source_zip_sha256']!=document['core']['source_sha256']:raise ValueError('Preview source changed')
    report['contract_core_sha256']=document['core_sha256'];report['contract_sha256']=sha(document);return raw,report

def arguments(document,sample):
    f,bindings=_execution(document) or (None,None)
    if f is None:raise ValueError('No explicit execution plan')
    p={v['id']:v['default'] for v in document['core']['parameters']};p.update(_values(document))
    return f,[sample if b['kind']=='sample' else p[b['id']] for b in bindings]

def reference(document,path,sample):
    validate(document,path);f,args=arguments(document,sample);return evaluate(f['ir'],args)

def native_source(document,path):
    """Generate independent scalar reference kernel; no imported C++ copied."""
    validate(document,path);plan=_execution(document)
    if plan is None:raise ValueError('No explicit execution plan')
    f,bindings=plan;ir=f['ir'];params=list(dict.fromkeys(b['id'] for b in bindings if b['kind']=='parameter'))
    def expr(n):
        op=n[0]
        if op=='input':return 'a'+str(n[1])
        if op=='local':return 'v'+str(n[1])
        if op=='f64':return float.fromhex(n[1]).hex()
        if op in ('pos','neg'):return '('+('+' if op=='pos' else '-')+expr(n[1])+')'
        return '('+expr(n[1])+{'add':'+','sub':'-','mul':'*','div':'/'}[op]+expr(n[2])+')'
    lines=['// Generated restricted scalar reference. Not a plugin or SkellNative backend.', '#include <limits>', 'static_assert(std::numeric_limits<double>::is_iec559 && sizeof(double)==8);','extern "C" double skell_sample(double sample, const double* p) noexcept {']
    for i,b in enumerate(bindings):lines.append(f'    const double a{i} = '+('sample' if b['kind']=='sample' else 'p['+str(params.index(b['id']))+']')+';')
    for i,d in enumerate(ir['locals']):lines.append(f'    const double v{i} = '+expr(d['expression'])+';')
    lines.append('    return '+expr(ir['return'])+';');lines.append('}')
    return '\n'.join(lines)+'\n',{'parameter_order':params,'core_sha256':document['core_sha256'],'function_id':f['id'],'compiler_policy':'strict IEEE binary64; no fast-math or FMA contraction; caller supplies finite inputs; division domain must be qualified','native_plugin':False}

def description(document,path):
    validate(document,path);out={'format':'skell-ir-description/1','not_skelllang_source':True,'core_sha256':document['core_sha256'],'parameters':document['core']['parameters'],'functions':document['core']['semantic']['functions'],'execution':document['execution']};return json.dumps(out,indent=2,allow_nan=False)+'\n'

def read(path):
    with Path(path).open('rb') as f:b=f.read(MAX_DOCUMENT+1)
    if len(b)>MAX_DOCUMENT:raise ValueError('Contract exceeds budget')
    return json.loads(b.decode('utf8'),object_pairs_hook=qp.unique,parse_constant=lambda v: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))
def write(path,doc):
    with Path(path).open('xb') as f:f.write(canonical(doc)+b'\n')

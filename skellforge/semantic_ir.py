"""Restricted straight-line double expression IR; no imported execution.
Identical operation trees are evidence within this subset, not C++ equivalence.
"""
from __future__ import annotations
import ast, math, re, zipfile
from pathlib import PurePosixPath
HEADER=re.compile(r'(?<![\w:])double\s+([A-Za-z_]\w*(?:::\w+)*)\s*\(([^{}();]{0,512})\)\s*\{([^{}]{1,4096})\}',re.ASCII)
PARAM=re.compile(r'double\s+([A-Za-z_]\w*)',re.ASCII)
LOCAL=re.compile(r'const\s+double\s+([A-Za-z_]\w*)\s*=\s*(.+)',re.S|re.ASCII)
OPS={ast.Add:'add',ast.Sub:'sub',ast.Mult:'mul',ast.Div:'div'}

def expression(s,env):
    # Reject Python-only syntax and integer expressions (different C++ typing).
    if len(s)>1024 or not re.fullmatch(r'[A-Za-z0-9_ .+*/()\-\t\r\n]+',s) or re.search(r'(?<=\d)_',s) or '**' in s or '//' in s or '++' in s or '--' in s:raise ValueError('Unsupported expression syntax')
    # C++ numeric lexemes are deliberately restricted to decimal double literals.
    tokens=re.findall(r'\b[A-Za-z_]\w*|(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?',s)
    for t in tokens:
        if t[0].isdigit() or t[0]=='.':
            if '.' not in t and 'e' not in t.lower():raise ValueError('Integer literal not supported')
    tree=ast.parse(s.strip(),mode='eval');count=0
    def lower(n,depth=0):
        nonlocal count
        count+=1
        if count>128 or depth>24:raise ValueError('Expression budget')
        if isinstance(n,ast.Name) and n.id in env:return env[n.id]
        if isinstance(n,ast.Constant) and type(n.value)==float and math.isfinite(n.value):return ['f64',n.value.hex()]
        if isinstance(n,ast.BinOp) and type(n.op) in OPS:return [OPS[type(n.op)],lower(n.left,depth+1),lower(n.right,depth+1)]
        if isinstance(n,ast.UnaryOp) and type(n.op) in (ast.USub,ast.UAdd):return ['neg' if isinstance(n.op,ast.USub) else 'pos',lower(n.operand,depth+1)]
        raise ValueError('Unsupported operation or unresolved symbol')
    return lower(tree.body)

def lower_function(params,body):
    inputs=[];env={};definitions=[];statements=body.split(';')
    if len(statements)>33 or statements[-1].strip():raise ValueError('Unsupported statement sequence')
    for p in params.split(',') if params.strip() else []:
        m=PARAM.fullmatch(p.strip())
        if not m or m[1] in env:raise ValueError('Unsupported signature')
        env[m[1]]=['input',len(inputs)];inputs.append(m[1])
    for i,statement in enumerate(statements[:-1]):
        s=statement.strip();m=LOCAL.fullmatch(s)
        if m and m[1] not in env:
            node=expression(m[2],env);definitions.append({'name':m[1],'expression':node});env[m[1]]=['local',len(definitions)-1]
        elif i==len(statements)-2 and s.startswith('return '):
            return {'type':'f64','inputs':inputs,'locals':definitions,'return':expression(s[7:],env)}
        else:raise ValueError('Unsupported state, call or control flow')
    raise ValueError('Missing return')

def signature(ir):return (len(ir['inputs']),[d['expression'] for d in ir['locals']],ir['return'])
def compare(a,b):
    return {'same_ordered_ir':signature(a)==signature(b),'qualification':'Restricted typed operation-tree identity only; no compiled C++ or audio equivalence.'}

def evaluate(ir,values):
    if len(values)!=len(ir['inputs']) or any(type(v) not in (float,int) or not math.isfinite(v) for v in values):raise ValueError('Invalid sample inputs')
    inputs=list(map(float,values));locals_=[]
    def calc(n):
        op=n[0]
        if op=='input':return inputs[n[1]]
        if op=='local':return locals_[n[1]]
        if op=='f64':return float.fromhex(n[1])
        a=calc(n[1]);b=calc(n[2]) if len(n)==3 else None
        if op=='neg':v=-a
        elif op=='pos':v=+a
        elif op=='add':v=a+b
        elif op=='sub':v=a-b
        elif op=='mul':v=a*b
        elif op=='div':v=a/b
        else:raise ValueError('Unknown operation')
        if not math.isfinite(v):raise ValueError('Nonfinite result')
        return v
    for d in ir['locals']:locals_.append(calc(d['expression']))
    return calc(ir['return'])

def analyze(project):
    from .studio_zip_import import archive_sha,checked,read_limited,mask,SOURCE,MAX_SOURCE,MAX_SCAN
    if archive_sha(project.path)!=project.digest:raise ValueError('Original ZIP changed')
    accepted=[];rejected=[];used=0;skipped=0
    with zipfile.ZipFile(project.path) as z:
        for i in checked(z):
            if PurePosixPath(i.filename).suffix.lower() not in SOURCE:continue
            if i.file_size>MAX_SOURCE or used+i.file_size>MAX_SCAN:skipped+=1;continue
            raw=read_limited(z,i,MAX_SOURCE);used+=len(raw)
            try:s=raw.decode('utf-8')
            except UnicodeDecodeError:skipped+=1;continue
            m=mask(s)
            for f in HEADER.finditer(m):
                if len(accepted)+len(rejected)>=512:
                    if archive_sha(project.path)!=project.digest:raise ValueError('Original ZIP changed during analysis')
                    return {'functions':accepted,'unsupported':rejected,'partial':True,'qualification':'Restricted f64 IR; no native equivalence.'}
                loc={'name':f[1],'path':i.filename,'line':s.count('\n',0,f.start())+1}
                # Masked source must not have hidden string or directive content.
                original=s[f.start(3):f.end(3)]
                if original!=f[3]:rejected.append({**loc,'reason':'Masked content in body'});continue
                try:accepted.append({**loc,'ir':lower_function(f[2],f[3])})
                except (ValueError,SyntaxError,RecursionError) as exc:rejected.append({**loc,'reason':str(exc)[:180]})
    if archive_sha(project.path)!=project.digest:raise ValueError('Original ZIP changed during analysis')
    return {'functions':accepted,'unsupported':rejected,'partial':bool(skipped),'qualification':'Restricted f64 IR; no preprocessing, overload resolution, state, native or audio equivalence.'}

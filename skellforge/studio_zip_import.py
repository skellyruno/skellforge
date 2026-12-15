"""Read-only, compiler-free source ZIP inspection. Never import or run archive code."""
from __future__ import annotations
import ast, copy, difflib, hashlib, json, re, stat, struct, unicodedata, zipfile, shutil
from pathlib import Path, PurePosixPath
from dataclasses import dataclass
MAX_ZIP=256*1024*1024; MAX_TOTAL=512*1024*1024; MAX_FILES=12000
MAX_SOURCE=1024*1024; MAX_SCAN=24*1024*1024; MAX_IMAGE=8*1024*1024
SOURCE={'.cpp','.cc','.cxx','.h','.hpp','.mm'}
# Mask comments, quoted strings and preprocessor lines before identifying literal calls.
TOK=re.compile(r'//[^\n]*|/\*[\s\S]*?\*/|(?:u8|u|U|L)?R"([^\s()\\]{0,16})\([\s\S]*?\)\1"|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|^[ \t]*\#[^\n]*(?:\\\n[^\n]*)*',re.M)
NAME=r'[A-Za-z_]\w*'; INT=r'-?\d{1,5}'
BOUNDS=re.compile(r'(?<![\w.>])('+NAME+r')\s*\.\s*setBounds\s*\(\s*('+INT+r')\s*,\s*('+INT+r')\s*,\s*('+INT+r')\s*,\s*('+INT+r')\s*\)')
SIZE=re.compile(r'(?<![\w.>])(?:this\s*->\s*)?setSize\s*\(\s*(\d{1,5})\s*,\s*(\d{1,5})\s*\)')
VISIBLE=re.compile(r'(?<![\w.>])(?:this\s*->\s*)?addAndMakeVisible\s*\(\s*&?('+NAME+r')\s*\)')
DECL=re.compile(r'\b(?:juce\s*::\s*)?(Slider|Label|TextButton|ToggleButton|ComboBox|ImageButton|DrawableButton)\s+('+NAME+r')\b')
ROTARY=re.compile(r'(?<![\w.>])('+NAME+r')\s*\.\s*setSliderStyle\s*\(\s*(?:juce\s*::\s*)?Slider\s*::\s*Rotary\w*\s*\)')

def mask(s):return TOK.sub(lambda m:''.join('\n' if c=='\n' else ' ' for c in m.group()),s)
def sha(b):return hashlib.sha256(b).hexdigest()
def archive_sha(path):
    with open(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest() if hasattr(hashlib,'file_digest') else _stream_sha(f)
def _stream_sha(f):
    h=hashlib.sha256()
    for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()
def checked(z):
    infos=z.infolist()
    if len(infos)>MAX_FILES or sum(i.file_size for i in infos)>MAX_TOTAL:raise ValueError('ZIP exceeds inspection budget')
    seen=set();file_keys=set()
    for i in infos:
        n=i.filename;parts=n.rstrip('/').split('/')
        if '\\' in n or ':' in n or any(p in ('','.','..') or p.rstrip(' .')!=p for p in parts) or any(ord(c)<32 for c in n):raise ValueError('Unsafe archive path')
        if any(re.search(r'[<>"|?*]',p) or p.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))} for p in parts):raise ValueError('Nonportable archive path')
        key=unicodedata.normalize('NFC',n.rstrip('/')).casefold()
        if key in seen:raise ValueError('Duplicate or aliased archive path')
        seen.add(key)
        if not i.is_dir():file_keys.add(key)
        mode=(i.external_attr>>16)&0o170000
        if mode not in (0,stat.S_IFREG,stat.S_IFDIR) or i.flag_bits&1:raise ValueError('Linked, special or encrypted archive entry')
        if i.file_size>1024*1024 and i.file_size>200*max(1,i.compress_size):raise ValueError('Excessive compression ratio')
    for key in seen:
        parts=key.split('/')
        if any('/'.join(parts[:j]) in file_keys for j in range(1,len(parts))):raise ValueError('Archive file is also a parent directory')
    return [i for i in infos if not i.is_dir()]
def read_limited(z,i,limit):
    if i.file_size>limit:raise ValueError('Entry exceeds read budget')
    with z.open(i) as f:b=f.read(limit+1)
    if len(b)!=i.file_size or len(b)>limit:raise ValueError('Invalid archive entry size')
    return b

def png_size(b):
    if len(b)<33 or b[:8]!=b'\x89PNG\r\n\x1a\n' or b[8:16]!=b'\0\0\0\rIHDR':raise ValueError('Not a PNG image')
    w,h=struct.unpack_from('>II',b,16)
    if not 1<=w<=4096 or not 1<=h<=4096 or w*h>8_000_000:raise ValueError('Image dimensions exceed preview budget')
    return w,h

# A deliberately small integer-only C++ expression interpreter. It never
# evaluates Python/C++ source, calls user functions, or resolves external names.
# Reject Python-only tokens and C++ forms with different arithmetic semantics.
RESIZED=re.compile(r'\bvoid\s+(?:[A-Za-z_]\w*\s*::\s*)?resized\s*\(\s*\)\s*(?:override\s*)?\{')
LOCAL=re.compile(r'(?:const\s+)?(?:int|auto)\s+('+NAME+r')\s*=\s*(.+)',re.S)
CALL=re.compile(r'('+NAME+r')\s*\.\s*setBounds\s*\((.*)\)',re.S)
BIND=re.compile(r'\b(?:SliderAttachment|ButtonAttachment|ComboBoxAttachment)\s*(?:>\s*)?\s*(?:\w+\s*)?\(\s*'+NAME+r'\s*,\s*')
STRING=re.compile(r'"([A-Za-z0-9_. :/+-]{1,100})"')

def integer_expr(expr,env):
    if len(expr)>256 or not re.fullmatch(r'[A-Za-z0-9_()+*/\- \t\r\n]+',expr) or re.search(r'\+\+|--|\*\*|//|\b0[0-9]+',expr):raise ValueError('Unsupported integer expression')
    if re.search(r'\b__width\b|\b__height\b|\b\d+[A-Za-z_]\w*',expr):raise ValueError('Unsupported token')
    for f,k in [('getWidth','__width'),('getHeight','__height')]:expr=re.sub(r'\b'+f+r'\s*\(\s*\)',k,expr)
    try:tree=ast.parse(expr.strip(),mode='eval')
    except (SyntaxError,ValueError,RecursionError) as exc:raise ValueError('Invalid expression') from exc
    def visit(node,depth=0):
        if depth>24:raise ValueError('Expression depth limit')
        if isinstance(node,ast.Constant) and type(node.value)==int:v=node.value
        elif isinstance(node,ast.Name) and node.id in env:v=env[node.id]
        elif isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):
            v=visit(node.operand,depth+1);v=-v if isinstance(node.op,ast.USub) else v
        elif isinstance(node,ast.BinOp) and isinstance(node.op,(ast.Add,ast.Sub,ast.Mult,ast.Div)):
            a,b=visit(node.left,depth+1),visit(node.right,depth+1)
            if isinstance(node.op,ast.Add):v=a+b
            elif isinstance(node.op,ast.Sub):v=a-b
            elif isinstance(node.op,ast.Mult):v=a*b
            else:
                if not b:raise ValueError('Division by zero')
                v=(abs(a)//abs(b))*(-1 if (a<0)!=(b<0) else 1)
        else:raise ValueError('Unsupported expression')
        if not -(2**31)<=v<2**31:raise ValueError('Integer overflow')
        return v
    return visit(tree.body)

def split_args(text,offset):
    result=[];depth=0;start=0
    for i,c in enumerate(text):
        if c=='(':depth+=1
        elif c==')':depth-=1
        elif c==',' and depth==0:
            result.append((start,i));start=i+1
        if depth<0:raise ValueError('Unbalanced arguments')
    if depth:raise ValueError('Unbalanced arguments')
    result.append((start,len(text)))
    if len(result)!=4:raise ValueError('Not a four-coordinate call')
    out=[]
    for a,b in result:
        t=text[a:b];left=len(t)-len(t.lstrip());right=len(t.rstrip())
        if left>=right:raise ValueError('Empty coordinate')
        out.append((offset+a+left,offset+a+right))
    return out

def flat_resized(src,m):
    matches=list(RESIZED.finditer(m))
    if len(matches)!=1:return None
    start=matches[0].end();end=m.find('}',start)
    # Conditional preprocessor alternatives can have multiple meanings.
    if end<0 or '{' in m[start:end] or len(m[start:end])>32768 or re.search(r'^\s*#\s*(?:if|ifdef|ifndef|elif|else|endif)\b',src,re.M):return None
    # A flat method must not contain control flow (including unbraced if/loops).
    if re.search(r'\b(?:if|else|for|while|switch|return|goto|do|try|catch)\b|\?',m[start:end]):return None
    return start,end

def responsive_layout(src,m,w,h,vis,counts):
    """Flat, single resized() only. All statements must be recognized.
    Keep dynamic expressions when editing: export adds a constant delta.
    Unknown code flow/overloads/conditional compilation abstain completely.
    """
    bounds=flat_resized(src,m)
    if bounds is None:return {}
    start,end=bounds
    env={'__width':w,'__height':h};locals_=[];found={}
    if m[start:end].split(';')[-1].strip():return {}
    for st in re.finditer(r'([^;]*);',m[start:end]):
        t=st[1];lead=len(t)-len(t.lstrip());t=t.strip();off=start+st.start(1)+lead
        if not t:continue
        local=LOCAL.fullmatch(t)
        if local:
            name=local[1];expr=local[2]
            if name in env or name in ('getWidth','getHeight'):return {}
            try:env[name]=integer_expr(expr,env)
            except ValueError:return {}
            locals_.append([name,expr]);continue
        call=CALL.fullmatch(t)
        if not call:return {}
        symbol=call[1]
        # An unrelated unsupported bounds call cannot mutate integer locals.
        # Exclude its geometry, but keep other uniquely identified calls.
        if counts.get(symbol)!=1 or symbol not in vis or symbol in env:
            if not (re.fullmatch(r'\s*getLocalBounds\s*\(\s*\)\s*',call[2]) or BOUNDS.fullmatch(t)):return {}
            continue
        try:
            spans=split_args(call[2],off+call.start(2));exprs=[src[a:b] for a,b in spans]
            if any(src[a:b]!=m[a:b] for a,b in spans):continue
            rect=[integer_expr(x,env) for x in exprs]
            if not safe_rect(rect):continue
        except ValueError:
            if not re.fullmatch(r'\s*getLocalBounds\s*\(\s*\)\s*',call[2]):return {}
            continue
        if all(re.fullmatch(INT,x) for x in exprs):continue
        found[symbol]={'rect':rect,'original':rect[:],'spans':[list(x) for x in spans],'expressions':exprs,'locals':copy.deepcopy(locals_),'layout':'responsive'}
    return found

# Bounded JUCE rectangle dataflow: values are copies; only explicit removeFrom
# on a mutable local consumes space. No arbitrary calls or code execution.
RECT_LOCAL=re.compile(r'(const\s+)?(auto|int|(?:juce\s*::\s*)?Rectangle\s*<\s*int\s*>)\s+('+NAME+r')\s*=\s*(.+)',re.S)
RECT_METHOD=re.compile(r'\s*\.\s*('+NAME+r')\s*\(')

def rectangle_expr(expr,env,rects,mutable):
    if len(expr)>512:raise ValueError('Rectangle expression too long')
    base=re.match(r'\s*(getLocalBounds\s*\(\s*\)|'+NAME+r')',expr)
    if not base:raise ValueError('Unknown rectangle base')
    name=base[1];local=name if name in rects else None
    if local:r=rects[local][:]
    elif re.fullmatch(r'getLocalBounds\s*\(\s*\)',name):r=[0,0,env['__width'],env['__height']]
    else:raise ValueError('Unknown rectangle')
    pos=base.end();steps=0
    while expr[pos:].strip():
        method=RECT_METHOD.match(expr,pos)
        if not method or steps>=12:raise ValueError('Unsupported rectangle operation')
        depth=1;end=method.end()
        while end<len(expr) and depth:
            if expr[end]=='(':depth+=1
            elif expr[end]==')':depth-=1
            end+=1
        if depth:raise ValueError('Unbalanced rectangle operation')
        argtext=expr[method.end():end-1];args=[];start=0;d=0
        for i,ch in enumerate(argtext):
            if ch=='(':d+=1
            elif ch==')':d-=1
            elif ch==',' and d==0:args.append(argtext[start:i]);start=i+1
        args.append(argtext[start:]);v=[integer_expr(a,env) for a in args];op=method[1];x,y,w,h=r
        if op=='reduced' and len(v) in (1,2) and min(v)>=0:
            dx,dy=v[0],v[-1];r=[x+dx,y+dy,w-2*dx,h-2*dy]
        elif op=='translated' and len(v)==2:r=[x+v[0],y+v[1],w,h]
        elif op in ('withWidth','withHeight','withX','withY','withTrimmedRight','withTrimmedBottom') and len(v)==1:
            a=v[0];r={'withWidth':[x,y,a,h],'withHeight':[x,y,w,a],'withX':[a,y,w,h],'withY':[x,a,w,h],'withTrimmedRight':[x,y,w-a,h],'withTrimmedBottom':[x,y,w,h-a]}[op]
        elif op in ('removeFromLeft','removeFromRight','removeFromTop','removeFromBottom') and len(v)==1 and v[0]>=0:
            if steps!=0 or local not in mutable:raise ValueError('Removal requires mutable local rectangle')
            a=min(v[0],w if op in ('removeFromLeft','removeFromRight') else h)
            if op=='removeFromLeft':r=[x,y,a,h];rest=[x+a,y,w-a,h]
            elif op=='removeFromRight':r=[x+w-a,y,a,h];rest=[x,y,w-a,h]
            elif op=='removeFromTop':r=[x,y,w,a];rest=[x,y+a,w,h-a]
            else:r=[x,y+h-a,w,a];rest=[x,y,w,h-a]
            rects[local]=rest
        else:raise ValueError('Unsupported rectangle operation: '+op)
        if min(r[2:])<0 or any(abs(a)>2**30 for a in r):raise ValueError('Unsupported rectangle result')
        steps+=1;pos=end
    return r

def rectangle_replay(statements,w,h):
    env={'__width':w,'__height':h};rects={};mutable=set();out=[]
    for t in statements:
        local=RECT_LOCAL.fullmatch(t)
        if local:
            const,typ,name,expr=local.groups()
            if name in env or name in rects or name in ('getWidth','getHeight','getLocalBounds'):raise ValueError('Duplicate local')
            if typ in ('int','auto'):
                try:env[name]=integer_expr(expr,env);out.append(None);continue
                except ValueError:
                    if typ=='int':raise
            rects[name]=rectangle_expr(expr,env,rects,mutable)
            if not const:mutable.add(name)
            out.append(None);continue
        call=CALL.fullmatch(t)
        if call:
            expr=call[2]
            try:spans=split_args(expr,0)
            except ValueError:r=rectangle_expr(expr,env,rects,mutable);out.append((call[1],r,'rectangle'));continue
            r=[integer_expr(expr[a:b],env) for a,b in spans];out.append((call[1],r,'integer'));continue
        # Standalone strip removal is common for margins. Require direct local.
        if re.fullmatch(NAME+r'\s*\.\s*removeFrom(?:Left|Right|Top|Bottom)\s*\(.+\)',t,re.S):
            rectangle_expr(t,env,rects,mutable);out.append(None);continue
        raise ValueError('Unknown resized statement')
    return out

def rectangle_layout(src,m,w,h,vis,counts,decl):
    bounds=flat_resized(src,m)
    if bounds is None:return {}
    start,end=bounds;body=m[start:end]
    if body.split(';')[-1].strip():return {}
    statements=[];offsets=[]
    for st in re.finditer(r'([^;]*);',body):
        t=st[1].strip()
        if not t:continue
        off=start+st.start(1)+len(st[1])-len(st[1].lstrip())
        if src[off:off+len(t)]!=t:return {} # no masked tokens in editable dataflow
        statements.append(t);offsets.append(off)
    if len(statements)>256:return {}
    try:results=rectangle_replay(statements,w,h)
    except ValueError:return {}
    found={}
    for i,result in enumerate(results):
        if result is None:continue
        symbol,rect,kind=result
        if kind!='rectangle' or counts.get(symbol)!=1 or symbol not in vis or symbol not in decl or not safe_rect(rect):continue
        call=CALL.fullmatch(statements[i]);a,b=call.span(2);off=offsets[i]
        found[symbol]={'rect':rect,'original':rect[:],'spans':[[off+a,off+b]],'expressions':[call[2]],'statements':statements[:i+1],'layout':'rectangle'}
    return found


def at_size(c,w,h,delta=None):
    if c['layout']=='rectangle':
        r=rectangle_replay(c['statements'],w,h)[-1][1]
        return [v+d for v,d in zip(r,delta or [0]*4)]
    env={'__width':w,'__height':h}
    for name,expr in c.get('locals',[]):env[name]=integer_expr(expr,env)
    r=[integer_expr(expr,env) for expr in c['expressions']]
    return [v+d for v,d in zip(r,delta or [0]*4)]

def source_metadata(src,m):
    # Literal-only evidence, not inferred bindings. Match the call prefix in
    # masked code, then read exactly one simple string from the original.
    labels={};bindings={};background=None
    for a in re.finditer(r'(?<![\w.>])('+NAME+r')\s*\.\s*(?:setButtonText|setText)\s*\(',m):
        b=STRING.match(src,re.compile(r'\s*').match(src,a.end()).end())
        if b:labels.setdefault(a[1],set()).add(b[1])
    for a in BIND.finditer(m):
        # whitespace in the masked string is not consumed by a literal prefix
        start=src.find('"',a.start(),a.end()+1)
        if start<0:continue
        b=STRING.match(src,start)
        if not b:continue
        tail=re.match(r'\s*,\s*('+NAME+r')\s*\)',src[b.end():])
        if tail:bindings.setdefault(tail[1],set()).add(b[1])
    fills=list(re.finditer(r'\b\w+\s*\.\s*fillAll\s*\(\s*(?:juce\s*::\s*)?Colour\s*\(\s*0[xX]([0-9a-fA-F]{8})\s*\)\s*\)',m))
    if len(fills)==1 and fills[0][1][:2].lower()=='ff':background='#'+fills[0][1][2:].lower()
    return {k:next(iter(v)) for k,v in labels.items() if len(v)==1},{k:next(iter(v)) for k,v in bindings.items() if len(v)==1},background

def candidate_name(n):
    p=PurePosixPath(n);s=p.stem.lower()
    return p.suffix.lower() in SOURCE and ('editor' in s or 'interface' in s or 'gui' in s)
def kind_for(symbol,decl,rot):
    t=decl.get(symbol)
    return 'knob' if t=='Slider' and symbol in rot else 'fader' if t=='Slider' else {'Label':'label','TextButton':'button','ToggleButton':'switch','ComboBox':'choice','ImageButton':'button','DrawableButton':'button'}.get(t,'unknown')

def safe_rect(v):
    x,y,w,h=v;return 0<=x<=4096 and 0<=y<=4096 and 1<=w<=4096 and 1<=h<=4096 and x+w<=4096 and y+h<=4096

@dataclass
class Imported:
    path:Path; digest:str; editors:list; images:list; notes:list
    def image(self,name):
        if name not in [i['path'] for i in self.images]:raise ValueError('Unknown image')
        if archive_sha(self.path)!=self.digest:raise ValueError('Original ZIP changed; reopen it')
        with zipfile.ZipFile(self.path) as z:
            checked(z);b=read_limited(z,z.getinfo(name),MAX_IMAGE);png_size(b);return b

def inspect_zip(path):
    path=Path(path).resolve()
    if path.stat().st_size>MAX_ZIP:raise ValueError('ZIP exceeds 256 MB import limit')
    before=archive_sha(path);notes=[];sources={};images=[];used=0
    with zipfile.ZipFile(path) as z:
        infos=checked(z)
        for i in sorted(infos,key=lambda i:(not candidate_name(i.filename),i.filename.casefold())):
            p=PurePosixPath(i.filename);ext=p.suffix.lower()
            if ext=='.png' and len(images)<128 and i.file_size<=MAX_IMAGE:
                try:
                    with z.open(i) as f:head=f.read(33)
                    w,h=png_size(head)
                except (ValueError,OSError,zipfile.BadZipFile):continue
                role='supplied screenshot (unverified)' if re.search(r'screenshot|capture|preview',i.filename,re.I) else 'image asset'
                images.append({'path':i.filename,'width':w,'height':h,'role':role})
            if ext not in SOURCE or i.file_size>MAX_SOURCE or used+i.file_size>MAX_SCAN:continue
            b=read_limited(z,i,MAX_SOURCE);used+=len(b)
            try:s=b.decode('utf-8')
            except UnicodeDecodeError:continue
            sources[i.filename]=(b,s,mask(s))
    if archive_sha(path)!=before:raise ValueError('ZIP changed during inspection')
    editors=[]
    for name,(b,s,m) in sources.items():
        if PurePosixPath(name).suffix.lower() not in {'.cpp','.cc','.cxx','.mm'}:continue
        if not candidate_name(name) and not ('AudioProcessorEditor' in m or 'addAndMakeVisible' in m):continue
        p=PurePosixPath(name);related=[v[2] for k,v in sources.items() if PurePosixPath(k).parent==p.parent and PurePosixPath(k).stem==p.stem and k!=name]
        combined=m+'\n'+'\n'.join(related)
        decl=dict((symbol,typ) for typ,symbol in DECL.findall(combined));vis=set(VISIBLE.findall(m));rot=set(ROTARY.findall(m))
        bounds=flat_resized(s,m)
        matches=list(BOUNDS.finditer(m,*bounds)) if bounds else [];counts={}
        for sym in re.findall(r'(?<![\w.>])('+NAME+r')\s*\.\s*setBounds\s*\(',m):counts[sym]=counts.get(sym,0)+1
        controls=[];skipped=[]
        for a in matches:
            symbol=a[1];rect=tuple(map(int,a.groups()[1:]))
            prior=max(m.rfind(';',bounds[0],a.start()),bounds[0]-1)
            if m[prior+1:a.start()].strip() or not re.match(r'\s*;',m[a.end():]) or counts[symbol]!=1 or symbol not in vis or not safe_rect(rect):skipped.append(symbol);continue
            # Only editable if exact literal spans match actual source bytes/text.
            spans=[list(a.span(j)) for j in range(2,6)]
            controls.append({'symbol':symbol,'kind':kind_for(symbol,decl,rot),'rect':list(rect),'original':list(rect),'spans':spans})
            if len(controls)>=128:break
        sizes={tuple(map(int,a.groups())) for a in SIZE.finditer(m)}
        sizes={v for v in sizes if 1<=v[0]<=4096 and 1<=v[1]<=4096}
        inferred=len(sizes)!=1
        w,h=next(iter(sizes)) if not inferred else (max([420]+[c['rect'][0]+c['rect'][2] for c in controls]),max([260]+[c['rect'][1]+c['rect'][3] for c in controls]))
        if not inferred:
            for symbol,c in {**responsive_layout(s,m,w,h,vis,counts),**rectangle_layout(s,m,w,h,vis,counts,decl)}.items():
                if len(controls)>=128:break
                controls.append({'symbol':symbol,'kind':kind_for(symbol,decl,rot),**c})
        labels,bindings,bg=source_metadata(s,m)
        for c in controls:
            c['label']=labels.get(c['symbol'],c['symbol']);c['binding']=bindings.get(c['symbol']);c.setdefault('layout','literal')
        controls=[c for c in controls if c['rect'][0]+c['rect'][2]<=w and c['rect'][1]+c['rect'][3]<=h]
        skipped=sorted((set(skipped)|set(counts))-set(c['symbol'] for c in controls))
        if controls or sizes:
            editors.append({'path':name,'sha256':sha(b),'width':w,'height':h,'inferred_canvas':inferred,'controls':controls,'skipped':skipped,'background':bg})
        if len(editors)>=32:break
    notes.append('Literal, restricted responsive integer and JUCE rectangle geometry. Custom paint and DSP behavior are not reconstructed; parameter names are source evidence only.')
    if not editors:notes.append('No supported editor found. Browse supplied PNG screenshots and assets; no fabricated interface.')
    return Imported(path,before,editors,images,notes)

def source_audit(project):
    if archive_sha(project.path)!=project.digest:raise ValueError('Original ZIP changed; reopen it')
    editors={e['path']:e for e in project.editors}
    counts={'recognized_editor':0,'other_source':0,'likely_audio_source':0,'build_or_script':0,'image':0,'other':0}
    audio=[]
    with zipfile.ZipFile(project.path) as z:
        for i in checked(z):
            p=PurePosixPath(i.filename);name=p.name.lower();ext=p.suffix.lower()
            if i.filename in editors:role='recognized_editor'
            elif ext in SOURCE and re.search(r'dsp|processor|audio|engine|filter|compress|reverb|delay|oscillat',name):
                role='likely_audio_source'
                if len(audio)<128:audio.append(i.filename)
            elif ext in SOURCE:role='other_source'
            elif ext in ('.py','.sh','.ps1','.bat','.cmd','.cmake') or name=='cmakelists.txt':role='build_or_script'
            elif ext in ('.png','.jpg','.jpeg','.svg','.bmp','.webp'):role='image'
            else:role='other'
            counts[role]+=1
    if archive_sha(project.path)!=project.digest:raise ValueError('Original ZIP changed during audit')
    return {'source_zip_sha256':project.digest,'file_counts':counts,'likely_audio_files_filename_evidence_only':audio,
            'editors':[{'path':e['path'],'editable_controls':len(e['controls']),'unresolved_bounds':e['skipped'],
                        'literal_parameter_evidence':{c['symbol']:c['binding'] for c in e['controls'] if c['binding'] is not None}} for e in project.editors],
            'protection':'Only recognized geometry spans may change; other member bytes checked on export. All code remains unexecuted.',
            'qualification':'Static source evidence only. No proof of DSP equivalence, actual UI fidelity or runtime parameter connectivity.'}

# Structural evidence graph. Deliberately lexical, not a C++ compiler. All
# links retain their provenance and never authorize edits or execution.
STRUCT_MAX_NODES=5000; STRUCT_MAX_EDGES=12000; STRUCT_MAX_FUNCTIONS=2500
STRUCT_MAX_NOTES=256
STRUCT_INCLUDE=re.compile(r'^\s*#\s*include\s*(["<])([^"<>\r\n]+)([">])\s*(?://[^\n]*)?$',re.M)
STRUCT_FUNCTION=re.compile(r'(?<=[;{}\n])[ \t]*(?:(?:inline|static|constexpr|virtual|extern|friend)\s+)*(?:[A-Za-z_]\w*(?:::\w+)*)(?:\s*[*&]+|\s+)(?P<name>[A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)*)\s*\([^{};]{0,512}\)\s*(?:(?:const|noexcept|override|final)\s*)*\{')
STRUCT_CALL=re.compile(r'(?<![\w:])([A-Za-z_]\w*(?:\s*::\s*[A-Za-z_]\w*)*)\s*\(')
STRUCT_PARAMETER=re.compile(r'(?<!\w)(getRawParameterValue|getParameter|getParameterAsValue)\s*\(')
STRUCT_PARAM_CTOR=re.compile(r'\b(?:AudioParameter(?:Float|Int|Bool|Choice)|ParameterID)\s*(?:>\s*\(|\s*[({])')
STRUCT_MATH={'sin','cos','tan','tanh','exp','exp2','log','log2','log10','pow','sqrt','abs','fabs','floor','ceil','clamp','min','max','fma','atan','atan2','hypot','isfinite'}
STRUCT_LIFECYCLE={'processBlock','processBlockBypassed','prepareToPlay','releaseResources','getStateInformation','setStateInformation','paint','resized','process','processSample'}
STRUCT_IGNORE={'if','for','while','switch','return','sizeof','alignof','static_cast','dynamic_cast','reinterpret_cast','const_cast','decltype','noexcept','catch','assert'}

def structural_graph(project):
    """Bounded archive-local graph; no extraction, include expansion or eval."""
    import bisect,posixpath
    if archive_sha(project.path)!=project.digest:raise ValueError('Original ZIP changed; reopen it')
    nodes={};edges={};notes=[];truncated=False;indexed={};used=0;skipped=0
    def warn(s):
        nonlocal truncated
        if len(notes)<STRUCT_MAX_NOTES:notes.append(s)
        else:truncated=True
    def node(kind,key,label,**meta):
        nonlocal truncated
        ident=kind+':'+key
        if ident not in nodes:
            if len(nodes)>=STRUCT_MAX_NODES:truncated=True;return None
            nodes[ident]={'id':ident,'kind':kind,'label':label,**meta}
        return ident
    def edge(a,b,relation,path,line,evidence):
        nonlocal truncated
        if a is None or b is None:return
        key=(a,b,relation,path,line,evidence)
        if key not in edges:
            if len(edges)>=STRUCT_MAX_EDGES:truncated=True;return
            edges[key]={'source':a,'target':b,'relation':relation,'path':path,'line':line,'evidence':evidence}
    with zipfile.ZipFile(project.path) as z:
        infos=checked(z);names={i.filename for i in infos}
        for i in sorted(infos,key=lambda i:(not candidate_name(i.filename),i.filename)):
            if PurePosixPath(i.filename).suffix.lower() not in SOURCE:continue
            if i.file_size>MAX_SOURCE or used+i.file_size>MAX_SCAN:skipped+=1;continue
            raw=read_limited(z,i,MAX_SOURCE);used+=len(raw)
            try:s=raw.decode('utf-8')
            except UnicodeDecodeError:skipped+=1;continue
            m=mask(s);linebreaks=[-1]+[a.start() for a in re.finditer('\n',s)]
            indexed[i.filename]=(s,m,linebreaks)
            node('file',i.filename,i.filename,sha256=sha(raw))
    def line(path,offset):return bisect.bisect_left(indexed[path][2],offset)
    def file_node(path):return node('file',path,path,indexed=path in indexed)
    functions=[];by_name={};by_file={};by_path={}
    for path,(s,m,_) in indexed.items():
        fid=file_node(path)
        # Inspect only real preprocessor tokens, not fake includes in comments
        # or string literals. Relative quoted includes resolve exactly; never
        # guess a build include path or read from the local machine.
        for token in TOK.finditer(s):
            directive=token.group()
            if not directive.lstrip().startswith('#'):continue
            inc=STRUCT_INCLUDE.fullmatch(directive)
            if not inc or (inc[1],inc[3]) not in {('"','"'),('<','>')}:continue
            target=inc[2];offset=token.start();ln=line(path,offset)
            rel=posixpath.normpath(posixpath.join(posixpath.dirname(path),target))
            if inc[1]=='"' and not target.startswith(('/', '\\')) and '\\' not in target and rel in names and not rel.startswith('../'):
                edge(fid,file_node(rel),'includes',path,ln,'exact archive-relative quoted include; preprocessing not evaluated')
            else:
                ext=node('unresolved-include',target,target)
                edge(fid,ext,'include-unresolved',path,ln,'literal include; search paths/conditions not evaluated')
        # Brace pairs built once, avoiding repeated scans on adversarial files.
        stack=[];pairs={}
        for b in re.finditer(r'[{}]',m):
            if b[0]=='{':stack.append(b.start())
            elif stack:pairs[stack.pop()]=b.start()
        end=-1
        for f in STRUCT_FUNCTION.finditer('\n'+m):
            start=f.start('name')-1;opening=f.end()-2;closing=pairs.get(opening)
            if start<end or closing is None:continue
            name=re.sub(r'\s+','',f['name']);short=name.split('::')[-1]
            if short in STRUCT_IGNORE:continue
            if len(functions)>=STRUCT_MAX_FUNCTIONS:truncated=True;break
            # Offset is not used as a cross-revision semantic identity.
            fun=node('function',path+'#'+str(start),name,path=path,line=line(path,start),lifecycle=short if short in STRUCT_LIFECYCLE else None)
            if fun is None:break
            info=(path,name,fun,opening+1,closing)
            functions.append(info);by_name.setdefault(name,[]).append(info);by_file.setdefault((path,short),[]).append(info);by_path.setdefault(path,[]).append(info)
            edge(fid,fun,'contains',path,line(path,start),'recognized function-definition syntax')
            end=closing
    def literal_parameter(path,s,m,match,kind,owner):
        # The opening delimiter is masked but the string itself must be exact.
        start=re.compile(r'\s*').match(s,match.end()).end()
        value=STRING.match(s,start)
        if not value:return
        param=node('parameter-literal',value[1],value[1])
        edge(owner,param,kind,path,line(path,match.start()),'exact literal text; object/parameter namespace not resolved')
    for path,name,fid,start,end in functions:
        s,m,_=indexed[path];body=m[start:end];owner=name.rpartition('::')[0]
        # Match local or fully qualified call syntax. Receiver/overload and
        # dynamic dispatch remain unresolved, even when a candidate exists.
        for c in STRUCT_CALL.finditer(body):
            call=re.sub(r'\s+','',c[1]);short=call.split('::')[-1];at=start+c.start();ln=line(path,at)
            if short in STRUCT_IGNORE:continue
            prev=c.start()-1
            while prev>=0 and body[prev].isspace():prev-=1
            member=prev>=0 and (body[prev]=='.' or body[max(0,prev-1):prev+1]=='->')
            if short in STRUCT_MATH and not member and (call==short or call=='std::'+short):
                target=node('math-operation',call,call);edge(fid,target,'math-call',path,ln,'mathematical function spelling; implementation not resolved')
            candidates=[]
            if not member:
                if '::' in call:candidates=by_name.get(call,[])
                else:
                    same=by_file.get((path,short),[])
                    candidates=[v for v in same if v[1].rpartition('::')[0]==owner]
            if len(candidates)==1:
                edge(fid,candidates[0][2],'call-candidate',path,ln,'unique indexed spelling/scope candidate; overload and dispatch not proven')
            elif short not in STRUCT_MATH or member:
                target=node('unresolved-call',call,call)
                edge(fid,target,'call-unresolved',path,ln,'member, ambiguous or external call; target not resolved')
        for p in STRUCT_PARAMETER.finditer(m,start,end):literal_parameter(path,s,m,p,'parameter-access',fid)
        # Operator presence is not algebraic equivalence, order or dataflow.
        for label,pattern in [('multiply',r'(?<!\*)\*(?![=*])'),('divide',r'/(?![=])'),('add',r'(?<!\+)\+(?![+=])'),('subtract',r'(?<!-)\-(?![-=>])')]:
            a=re.search(pattern,body)
            if a:edge(fid,node('operator-token',label,label),'operator-token',path,line(path,start+a.start()),'operator spelling only; may be pointer/unary syntax')
    for path,(s,m,_) in indexed.items():
        for p in STRUCT_PARAM_CTOR.finditer(m):literal_parameter(path,s,m,p,'parameter-declaration-candidate',file_node(path))
    for editor in project.editors:
        path=editor['path'];fid=file_node(path)
        for c in editor['controls']:
            control=node('control',path+'#'+c['symbol'],c['label'],symbol=c['symbol'],control_kind=c['kind'])
            edge(fid,control,'editor-control',path,None,'R3 recognized editable control')
            if c['binding'] is not None:
                edge(control,node('parameter-literal',c['binding'],c['binding']),'binding-literal',path,None,'R3 literal attachment evidence; not runtime connectivity')
    if archive_sha(project.path)!=project.digest:raise ValueError('Original ZIP changed during structural analysis')
    if skipped:warn(f'{skipped} source files skipped by size, encoding or total scan budget')
    return {'schema':1,'source_zip_sha256':project.digest,'indexed_source_files':len(indexed),'skipped_source_files':skipped,'truncated':truncated,'notes':notes,'nodes':list(nodes.values()),'edges':list(edges.values()),'qualification':'Static lexical graph. No compiler/type resolution, complete call graph, mathematical equivalence or runtime audio proof.'}

def validate_edits(editor,rects):
    by={c['symbol']:c for c in editor['controls']}
    if set(rects)!=set(by):raise ValueError('Control identities changed')
    for sym,r in rects.items():
        if not isinstance(r,(tuple,list)) or len(r)!=4 or any(type(v)!=int for v in r) or not safe_rect(r) or r[0]+r[2]>editor['width'] or r[1]+r[3]>editor['height']:raise ValueError('Invalid geometry for '+sym)
        c=by[sym]
        if c['layout'] in ('responsive','rectangle'):
            delta=[v-o for v,o in zip(r,c['original'])]
            if any(delta):
                for scale in (.8,1.,1.25,1.5):
                    w,h=round(editor['width']*scale),round(editor['height']*scale)
                    if not (1<=w<=4096 and 1<=h<=4096):continue
                    original=at_size(c,w,h)
                    def fits(a):return safe_rect(a) and a[0]+a[2]<=w and a[1]+a[3]<=h
                    if fits(original) and not fits(at_size(c,w,h,delta)):raise ValueError('Edit leaves canvas at sampled resize: '+sym)
    return by

def edited_source(project,index,rects):
    if archive_sha(project.path)!=project.digest:raise ValueError('Original ZIP changed; reopen it')
    editor=project.editors[index];by=validate_edits(editor,rects)
    with zipfile.ZipFile(project.path) as z:
        checked(z);raw=read_limited(z,z.getinfo(editor['path']),MAX_SOURCE)
    if sha(raw)!=editor['sha256']:raise ValueError('Source fingerprint mismatch')
    src=raw.decode('utf-8');edits=[]
    for sym,c in by.items():
        if c['layout']=='rectangle':
            a,b=c['spans'][0];expr=c['expressions'][0]
            if src[a:b]!=expr:raise ValueError('Rectangle anchor mismatch')
            dx,dy,dw,dh=[n-o for n,o in zip(rects[sym],c['original'])]
            suffix=(f'.translated({dx}, {dy})' if dx or dy else '')+(f'.withTrimmedRight({-dw})' if dw else '')+(f'.withTrimmedBottom({-dh})' if dh else '')
            if suffix:edits.append((a,b,expr+suffix))
            continue
        for j,((a,b),old,new) in enumerate(zip(c['spans'],c['original'],rects[sym])):
            if c['layout']=='responsive':
                if src[a:b]!=c['expressions'][j]:raise ValueError('Expression anchor mismatch')
                if old!=new:
                    delta=new-old
                    edits.append((a,b,'('+src[a:b]+') '+('+' if delta>0 else '-')+' '+str(abs(delta))))
            else:
                if int(src[a:b])!=old:raise ValueError('Source anchor mismatch')
                if old!=new:edits.append((a,b,str(new)))
    result=src
    for a,b,t in sorted(edits,reverse=True):result=result[:a]+t+result[b:]
    return editor,src,result

def make_diff(project,index,rects):
    editor,src,result=edited_source(project,index,rects)
    name=editor['path']
    # Preserve original newlines; conventional unified diff for review, never auto-apply.
    return ''.join(difflib.unified_diff(src.splitlines(True),result.splitlines(True),fromfile='a/'+name,tofile='b/'+name))

def save_design(project,index,rects,dest):
    editor=project.editors[index];validate_edits(editor,rects)
    patch=make_diff(project,index,rects)
    payload={'schema':1,'type':'forge-imported-ui-experimental','source_zip_sha256':project.digest,'editor':editor['path'],'source_sha256':editor['sha256'],'canvas':[editor['width'],editor['height']],'rects':rects,'preview':'static-reconstruction-not-runtime'}
    with zipfile.ZipFile(dest,'x',zipfile.ZIP_DEFLATED) as z:
        z.writestr('design.json',json.dumps(payload,indent=2));z.writestr('geometry-review.diff',patch)
    return dest


def export_source(project,index,rects,dest):
    return export_sources(project,{index:rects},dest)

def export_sources(project,changes,dest):
    """New archive, all edited editors, SHA-256 verification of every member.
    Never extract or execute imported code. Original archive remains unchanged.
    """
    if not changes:raise ValueError('No editors selected')
    # Re-derive editable anchors from original bytes, never trust mutable UI metadata.
    fresh=inspect_zip(project.path)
    if fresh.digest!=project.digest or fresh.editors!=project.editors:raise ValueError('Original inspection metadata changed; reopen it')
    project=fresh
    replacements={}
    for index,rects in changes.items():
        if type(index)!=int or not 0<=index<len(project.editors):raise ValueError('Invalid editor index')
        editor,src,result=edited_source(project,index,rects)
        if editor['path'] in replacements:raise ValueError('Duplicate editor source')
        replacements[editor['path']]=(editor['sha256'],result.encode('utf-8'))
    dest=Path(dest);created=False;expected={}
    try:
        with dest.open('xb') as stream:
            created=True
            with zipfile.ZipFile(project.path) as old,zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED,allowZip64=True) as new:
                checked(old)
                for entry in old.infolist():
                    info=copy.copy(entry);name=entry.filename
                    if name in replacements:
                        digest,result=replacements[name]
                        if sha(read_limited(old,entry,MAX_SOURCE))!=digest:raise ValueError('Source changed during export')
                        new.writestr(info,result);expected[name]=sha(result)
                    elif entry.is_dir():new.writestr(info,b'');expected[name]=sha(b'')
                    else:
                        h=hashlib.sha256()
                        with old.open(entry) as r,new.open(info,'w') as w:
                            for chunk in iter(lambda:r.read(1024*1024),b''):h.update(chunk);w.write(chunk)
                        expected[name]=h.hexdigest()
            if archive_sha(project.path)!=project.digest:raise ValueError('Original ZIP changed during export')
        with zipfile.ZipFile(dest) as z:
            checked(z)
            if z.namelist()!=list(expected):raise ValueError('Export member list mismatch')
            for entry in z.infolist():
                with z.open(entry) as f:
                    if _stream_sha(f)!=expected[entry.filename]:raise ValueError('Export member hash mismatch: '+entry.filename)
        reopened=inspect_zip(dest)
        by_path={e['path']:e for e in reopened.editors}
        for index,rects in changes.items():
            original=project.editors[index];new=by_path.get(original['path'])
            if new is None:raise ValueError('Export no longer reconstructs editor')
            if {c['symbol']:c['rect'] for c in new['controls']}!={k:list(v) for k,v in rects.items()}:raise ValueError('Export geometry round-trip mismatch')
            if {c['symbol']:(c['binding'],c['kind'],c['label']) for c in original['controls']}!={c['symbol']:(c['binding'],c['kind'],c['label']) for c in new['controls']}:raise ValueError('Export control identity/binding evidence changed')
        return dest
    except Exception:
        if created:dest.unlink(missing_ok=True)
        raise


# Tk workspace is optional: the model and tests have no GUI dependency.
class ImportWorkspace:
    def __init__(self,app,parent):
        import tkinter as tk
        from tkinter import ttk
        self.tk=tk;self.app=app;self.parent=parent;self.project=None;self.index=0;self.rects={};self.selected=None;self.drag=None;self.photo=None;self.loading=False;self.undo=[];self.redo=[];self.mode='layout';self.saved_editors={};self.original_view=False
        bg='#090b0b';panel='#141818';white='#f0f3ef';green='#90ff44';muted='#97a6a0';self.bg=bg
        bar=tk.Frame(parent,bg=bg);bar.pack(fill='x',padx=10,pady=8)
        for text,fn in [('IMPORT SOURCE ZIP',self.open),('UNDO',self.do_undo),('REDO',self.do_redo),('SAVE EDITS + DIFF',self.save),('EXPORT EDITED ZIP',self.export_edited),('BEFORE / AFTER',self.toggle_original),('DISCOVERY LAB',self.discovery_lab)]:
            tk.Button(bar,text=text,command=fn,bg=panel,fg=green,activebackground='#26332a',activeforeground=white,relief='flat',padx=9,pady=7).pack(side='left',padx=(0,6))
        self.status=tk.Label(parent,text='No compilation • no source execution • original ZIP stays unchanged',bg=bg,fg=muted,anchor='w');self.status.pack(fill='x',padx=12)
        body=tk.Frame(parent,bg=bg);body.pack(fill='both',expand=True,padx=10,pady=8)
        left=tk.Frame(body,bg=panel,width=220);left.pack(side='left',fill='y',padx=(0,8));left.pack_propagate(False)
        def title(p,t):tk.Label(p,text=t,bg=panel,fg=green,anchor='w',font=('Segoe UI',9,'bold')).pack(fill='x',padx=8,pady=(4,2))
        title(left,'SOURCE EDITORS');self.editors=tk.Listbox(left,bg=panel,fg=white,selectbackground='#34512c',selectforeground=white,exportselection=False,relief='flat',height=2);self.editors.pack(fill='x',padx=7);self.editors.bind('<<ListboxSelect>>',self.pick_editor)
        title(left,'SCREENSHOTS / ASSETS');self.images=tk.Listbox(left,bg=panel,fg=white,selectbackground='#34512c',selectforeground=white,exportselection=False,relief='flat',height=2);self.images.pack(fill='both',expand=True,padx=7,pady=(0,8));self.images.bind('<<ListboxSelect>>',self.pick_image)
        right=tk.Frame(body,bg=panel,width=170);right.pack(side='right',fill='y',padx=(8,0));right.pack_propagate(False)
        title(right,'GEOMETRY');self.symbol=tk.Label(right,text='Select a control',bg=panel,fg=white,wraplength=150);self.symbol.pack(fill='x',padx=8,pady=4)
        self.fields={}
        for key in ['X','Y','W','H']:
            row=tk.Frame(right,bg=panel);row.pack(fill='x',padx=8,pady=4);tk.Label(row,text=key,bg=panel,fg=muted,width=3).pack(side='left');e=tk.Entry(row,bg='#202727',fg=white,insertbackground=white,relief='flat',width=9);e.pack(side='left',fill='x',expand=True);self.fields[key]=e
        self.apply_button=tk.Button(right,text='APPLY GEOMETRY',command=self.apply,bg='#26332a',fg=green,disabledforeground=muted,relief='flat');self.apply_button.pack(fill='x',padx=8,pady=8)
        self.detail=tk.Label(right,text='Literal bounds and restricted responsive expressions. No build runs.',bg=panel,fg=muted,wraplength=150,justify='left');self.detail.pack(fill='x',padx=8,pady=7)
        tk.Button(left,text='SOURCE AUDIT',command=self.audit,bg='#26332a',fg=green,relief='flat',font=('Segoe UI',9),pady=1).pack(fill='x',padx=8,pady=(0,2))
        tk.Button(left,text='STRUCTURAL MAP',command=self.structure,bg='#26332a',fg=green,relief='flat',font=('Segoe UI',9),pady=1).pack(fill='x',padx=8,pady=(0,2))
        tk.Button(left,text='SEMANTIC IR',command=self.semantic,bg='#26332a',fg=green,relief='flat',font=('Segoe UI',9),pady=1).pack(fill='x',padx=8,pady=(0,2))
        tk.Button(left,text='ASSET COMPOSITE',command=self.asset_preview,bg='#26332a',fg=green,relief='flat',font=('Segoe UI',9),pady=1).pack(fill='x',padx=8,pady=(0,2))
        tk.Button(left,text='SHARED CONTRACT',command=self.shared_contract,bg='#26332a',fg=green,relief='flat',font=('Segoe UI',9),pady=1).pack(fill='x',padx=8,pady=(0,2))
        self.canvas=tk.Canvas(body,bg='#101313',highlightthickness=1,highlightbackground='#2e3a35');self.canvas.pack(side='left',fill='both',expand=True)
        self.canvas.bind('<Configure>',lambda e:self.draw());self.canvas.bind('<Button-1>',self.down);self.canvas.bind('<B1-Motion>',self.move);self.canvas.bind('<ButtonRelease-1>',self.up);self.inspect()
    def discovery_lab(self):
        from .discovery_view import show
        return show(self.parent)
    def audit(self):
        if not self.project or self.loading:return
        import threading,queue
        project=self.project;self.loading=True;q=queue.Queue();self.notify('Inspecting source evidence — no code execution')
        def worker():
            try:q.put((source_audit(project),None))
            except Exception as exc:q.put((None,str(exc)))
        def poll():
            try:report,error=q.get_nowait()
            except queue.Empty:self.parent.after(60,poll);return
            self.loading=False
            if error:self.notify('Source audit failed: '+error);return
            self.show_audit(report);self.notify('Source audit complete — static evidence, not audio qualification')
        threading.Thread(target=worker,daemon=True).start();self.parent.after(60,poll)
    def structure(self):
        if not self.project or self.loading:return
        import threading,queue
        project=self.project;self.loading=True;q=queue.Queue();self.notify('Indexing structural source evidence — no compilation')
        def worker():
            try:q.put((structural_graph(project),None))
            except Exception as exc:q.put((None,str(exc)))
        def poll():
            try:report,error=q.get_nowait()
            except queue.Empty:self.parent.after(60,poll);return
            self.loading=False
            if error:self.notify('Structural analysis failed: '+error);return
            self.show_structure(report);self.notify('Structural analysis complete — static candidates, not runtime proof')
        threading.Thread(target=worker,daemon=True).start();self.parent.after(60,poll)
    def semantic(self):
        from .semantic_ir import analyze
        self._analysis_worker(analyze,self.show_semantic,'Semantic IR')
    def _pillow_ready(self):
        try:
            from PIL import Image,ImageTk
        except (ImportError,OSError) as exc:
            self.notify("Asset composite requires optional Pillow for this Python runtime; geometry and PNG gallery remain available.")
            return False
        return True
    def asset_preview(self):
        if not self._pillow_ready():
            from .tk_asset_preview import prepare,show
            def fallback(project):
                if archive_sha(project.path)!=project.digest:raise ValueError('Original ZIP changed')
                result=prepare(project.path)
                if result[3]['source_zip_sha256']!=project.digest:raise ValueError('Original ZIP changed')
                return result
            self._analysis_worker(fallback,lambda result:show(self.parent,result),'Tk asset preview')
            return
        from .quick4_asset_preview import render_zip
        def work(project):
            if archive_sha(project.path)!=project.digest:raise ValueError('Original ZIP changed')
            result=render_zip(project.path)
            if archive_sha(project.path)!=project.digest:raise ValueError('Original ZIP changed during preview')
            return result
        self._analysis_worker(work,self.show_asset_preview,'Asset composite')
    def shared_contract(self):
        if not self._pillow_ready():return
        from . import shared_contract as sc
        def work(project):
            doc=sc.build(project.path)
            if doc['core']['source_sha256']!=project.digest:raise ValueError('Original ZIP changed')
            return project.path,doc,sc.render(doc,project.path)
        self._analysis_worker(work,self.show_shared_contract,'Shared contract')
    def show_shared_contract(self,result):
        import io
        from tkinter import ttk,filedialog
        from PIL import Image,ImageTk
        from . import shared_contract as sc
        path,doc,preview=result;tk=self.tk;top=tk.Toplevel(self.parent);top.title('Forge | Shared Software Contract');top.geometry('1010x575');top.minsize(700,450);top.configure(bg=self.bg)
        top.contract=doc
        tk.Label(top,text='SHARED SOFTWARE  /  CONTRACT V1',bg=self.bg,fg='#90ff44',font=('Segoe UI',14,'bold')).pack(anchor='w',padx=12,pady=(10,2))
        tk.Label(top,text='Offline composite • Preview state only • DSP bindings require explicit authorization',bg=self.bg,fg='#97a6a0').pack(anchor='w',padx=12)
        body=tk.Frame(top,bg=self.bg);body.pack(fill='both',expand=True,padx=12,pady=8)
        image_label=tk.Label(body,bg=self.bg);image_label.pack(fill='both',expand=True)
        def show(raw):
            im=Image.open(io.BytesIO(raw));im.thumbnail((970,350),Image.Resampling.LANCZOS);top.contract_photo=ImageTk.PhotoImage(im,master=top);image_label.configure(image=top.contract_photo)
        show(preview[0]);params={p['id']:p for p in doc['core']['parameters']};chosen=tk.StringVar(value=next(iter(params),''));value=tk.StringVar();status=tk.StringVar(value=f"{len(params)} parameter IDs  •  {len(doc['core']['semantic']['functions'])} restricted functions  •  unbound execution")
        bar=tk.Frame(top,bg=self.bg);bar.pack(fill='x',padx=12,pady=5)
        tk.Label(bar,text='PARAMETER',bg=self.bg,fg='#97a6a0').pack(side='left');cb=ttk.Combobox(bar,textvariable=chosen,values=list(params),state='readonly',width=17);cb.pack(side='left',padx=6)
        def select(*_):
            if chosen.get() in params:value.set(str(top.contract['preview_values'].get(chosen.get(),params[chosen.get()]['default'])))
        cb.bind('<<ComboboxSelected>>',select);select();tk.Entry(bar,textvariable=value,width=12).pack(side='left',padx=6)
        def apply():
            try:
                new=sc.edit_preview(top.contract,path,{chosen.get():float(value.get())});raw,report=sc.render(new,path);top.contract=new;show(raw);status.set('Preview updated • Original source and semantic core unchanged')
            except Exception as exc:status.set('Rejected: '+str(exc))
        def save():
            dest=filedialog.asksaveasfilename(parent=top,defaultextension='.json',filetypes=[('Shared contract','*.json')])
            if dest:
                try:sc.validate(top.contract,path);sc.write(dest,top.contract);status.set('Saved validated contract (no source modifications)')
                except Exception as exc:status.set('Rejected: '+str(exc))
        top.apply_contract=apply;top.contract_parameter=chosen;top.contract_value=value
        def open_computation():
            from .computational_view import show as show_computation
            src=filedialog.askopenfilename(parent=top,filetypes=[('Computation graph','*.json')])
            if src:
                try:show_computation(top,path,top.contract,sc.read(src))
                except Exception as exc:status.set('Rejected: '+str(exc))
        tk.Button(top,text='OPEN COMPUTATION GRAPH',command=open_computation,bg='#26332a',fg='#90ff44',relief='flat').pack(anchor='w',padx=12,pady=(0,4))
        tk.Button(bar,text='APPLY PREVIEW',command=apply,bg='#26332a',fg='#90ff44').pack(side='left',padx=6);tk.Button(bar,text='EXPORT CONTRACT',command=save,bg='#26332a',fg='#90ff44').pack(side='right')
        tk.Label(top,textvariable=status,bg=self.bg,fg='#97a6a0',wraplength=950).pack(anchor='w',padx=12,pady=(0,8))
    def _analysis_worker(self,work,show,label):
        if not self.project or self.loading:return
        import threading,queue
        project=self.project;self.loading=True;q=queue.Queue();self.notify(label+' — no source execution')
        def worker():
            try:q.put((work(project),None))
            except Exception as exc:q.put((None,str(exc)))
        def poll():
            try:report,error=q.get_nowait()
            except queue.Empty:self.parent.after(60,poll);return
            self.loading=False
            if error:self.notify(label+' failed: '+error);return
            try:show(report)
            except Exception as exc:self.notify(label+' display failed: '+str(exc));return
            self.notify(label+' ready — offline evidence only')
        threading.Thread(target=worker,daemon=True).start();self.parent.after(60,poll)
    def show_semantic(self,report):
        tk=self.tk;top=tk.Toplevel(self.parent);top.title('Forge | Semantic IR / DEV');top.geometry('820x560');top.configure(bg=self.bg)
        tk.Label(top,text='RESTRICTED DOUBLE EXPRESSION IR',bg=self.bg,fg='#90ff44',font=('Segoe UI',14,'bold')).pack(anchor='w',padx=12,pady=10)
        tk.Label(top,text=report['qualification'],bg=self.bg,fg='#97a6a0',wraplength=780,justify='left').pack(anchor='w',padx=12)
        bar=tk.Frame(top,bg=self.bg);bar.pack(fill='x',padx=12,pady=(8,0))
        tk.Label(bar,text=f"{len(report['functions'])} lowered  |  {len(report['unsupported'])} unsupported"+('  |  PARTIAL' if report['partial'] else ''),bg=self.bg,fg='#90ff44').pack(side='left')
        def copy_ir():top.clipboard_clear();top.clipboard_append(json.dumps(report,indent=2))
        tk.Button(bar,text='COPY IR JSON',command=copy_ir,bg='#26332a',fg='#90ff44',relief='flat').pack(side='right')
        frame=tk.Frame(top,bg=self.bg);frame.pack(fill='both',expand=True,padx=12,pady=10)
        scroll=tk.Scrollbar(frame);scroll.pack(side='right',fill='y')
        body=tk.Text(frame,bg='#141818',fg='#f0f3ef',wrap='word',yscrollcommand=scroll.set,padx=12,pady=10);body.pack(side='left',fill='both',expand=True);scroll.config(command=body.yview)
        body.tag_configure('heading',foreground='#90ff44',font=('Segoe UI',12,'bold'));body.tag_configure('muted',foreground='#97a6a0')
        def formula(node,ir):
            op=node[0]
            if op=='input':return ir['inputs'][node[1]]
            if op=='local':return ir['locals'][node[1]]['name']
            if op=='f64':return repr(float.fromhex(node[1]))
            if op in ('pos','neg'):return '('+('+' if op=='pos' else '-')+formula(node[1],ir)+')'
            return '('+formula(node[1],ir)+' '+{'add':'+','sub':'-','mul':'*','div':'/'}[op]+' '+formula(node[2],ir)+')'
        for f in report['functions']:
            ir=f['ir'];body.insert('end',f['name']+'  /  f64\n','heading');body.insert('end',f['path']+':'+str(f['line'])+'\n','muted');body.insert('end','Inputs: '+', '.join(ir['inputs'])+'\n')
            for d in ir['locals']:body.insert('end',d['name']+' = '+formula(d['expression'],ir)+'\n')
            body.insert('end','Return: '+formula(ir['return'],ir)+'\n\n')
        if report['unsupported']:body.insert('end','UNSUPPORTED — NO BEHAVIOR INFERRED\n','heading')
        for f in report['unsupported']:body.insert('end',f['name']+' — '+f['reason']+'\n');body.insert('end',f['path']+':'+str(f['line'])+'\n','muted')
        if not report['functions'] and not report['unsupported']:body.insert('end','No supported straight-line double functions found.\n')
        body.config(state='disabled');top.semantic_text=body
    def show_asset_preview(self,result):
        import base64
        raw,report=result;tk=self.tk;top=tk.Toplevel(self.parent);top.title('Quick4 | Asset Composite / NOT LIVE');top.geometry('1040x470');top.configure(bg=self.bg)
        tk.Label(top,text='OFFLINE ASSET COMPOSITE — NOT A NATIVE CAPTURE',bg=self.bg,fg='#90ff44',font=('Segoe UI',13,'bold')).pack(anchor='w',padx=12,pady=10)
        from PIL import Image,ImageTk
        import io
        image=Image.open(io.BytesIO(raw));image.thumbnail((1000,470),Image.Resampling.LANCZOS);top.preview_photo=ImageTk.PhotoImage(image,master=top)
        tk.Label(top,image=top.preview_photo,bg=self.bg).pack(fill='both',expand=True)
        tk.Label(top,text='\n'.join(report['warnings'][:5]),bg=self.bg,fg='#97a6a0',wraplength=1000,justify='left').pack(anchor='w',padx=12,pady=8)
        top.preview_report=report
    def show_structure(self,report):
        from tkinter import ttk
        tk=self.tk;top=tk.Toplevel(self.parent);top.title('Forge | Structural Intelligence');top.geometry('920x610');top.minsize(620,420);top.configure(bg=self.bg)
        tk.Label(top,text='STRUCTURAL INTELLIGENCE  /  SOURCE GRAPH',bg=self.bg,fg='#90ff44',font=('Segoe UI',13,'bold')).pack(anchor='w',padx=14,pady=(12,3))
        nodes={n['id']:n for n in report['nodes']};adj={k:[] for k in nodes}
        for e in report['edges']:
            adj[e['source']].append((True,e));adj[e['target']].append((False,e))
        status=f"{report['indexed_source_files']} source files  •  {len(nodes)} nodes  •  {len(report['edges'])} relationships"
        if report['truncated'] or report['skipped_source_files']:status+='  •  PARTIAL INDEX'
        tk.Label(top,text=status,bg=self.bg,fg='#f0f3ef').pack(anchor='w',padx=14)
        tk.Label(top,text='Static evidence • double-click a relationship to navigate • candidates are not runtime connections.',bg=self.bg,fg='#97a6a0',wraplength=850,justify='left').pack(anchor='w',padx=14,pady=(3,8))
        bar=tk.Frame(top,bg=self.bg);bar.pack(fill='x',padx=14,pady=(0,8));tk.Label(bar,text='FILTER',bg=self.bg,fg='#97a6a0').pack(side='left')
        query=tk.StringVar();tk.Entry(bar,textvariable=query,bg='#202727',fg='#f0f3ef',insertbackground='#f0f3ef',relief='flat').pack(side='left',fill='x',expand=True,padx=8,ipady=4)
        kind=tk.StringVar(value='All');ttk.Combobox(bar,textvariable=kind,values=['All']+sorted({n['kind'] for n in nodes.values()}),state='readonly',width=20).pack(side='left')
        tk.Button(bar,text='COPY GRAPH JSON',command=lambda:(top.clipboard_clear(),top.clipboard_append(json.dumps(report,indent=2,ensure_ascii=False))),bg='#26332a',fg='#90ff44',relief='flat').pack(side='left',padx=(8,0))
        pane=tk.PanedWindow(top,orient='horizontal',bg=self.bg,sashwidth=8,bd=0);pane.pack(fill='both',expand=True,padx=14,pady=(0,12))
        left=tk.Frame(pane,bg='#141818');right=tk.Frame(pane,bg='#141818');pane.add(left,minsize=220,width=300);pane.add(right,minsize=260)
        tk.Label(left,text='COMPONENTS / SYMBOLS',bg='#141818',fg='#90ff44',font=('Segoe UI',10,'bold')).pack(anchor='w',padx=8,pady=7)
        ls=tk.Listbox(left,bg='#141818',fg='#f0f3ef',selectbackground='#34512c',selectforeground='#f0f3ef',exportselection=False,relief='flat');sb=tk.Scrollbar(left,command=ls.yview);ls.config(yscrollcommand=sb.set);sb.pack(side='right',fill='y');ls.pack(fill='both',expand=True,padx=6,pady=(0,8))
        tk.Label(right,text='CONNECTED EVIDENCE',bg='#141818',fg='#90ff44',font=('Segoe UI',10,'bold')).pack(anchor='w',padx=8,pady=7)
        detail=tk.Text(right,bg='#141818',fg='#f0f3ef',wrap='word',font=('Consolas',10),padx=10,pady=6,relief='flat');ds=tk.Scrollbar(right,command=detail.yview);detail.config(yscrollcommand=ds.set);ds.pack(side='right',fill='y');detail.pack(fill='both',expand=True);detail.tag_configure('title',foreground='#90ff44',font=('Segoe UI',12,'bold'));detail.tag_configure('muted',foreground='#97a6a0')
        visible=[];links=[]
        def selected(event=None):
            ix=ls.curselection();links.clear();detail.config(state='normal');detail.delete('1.0','end')
            if ix:
                key=visible[ix[0]];n=nodes[key];detail.insert('end',n['label']+'\n','title');detail.insert('end',n['kind']+'\n','muted')
                if n.get('path'):detail.insert('end',f"{n['path']}:{n['line']}\n",'muted')
                if n.get('lifecycle'):detail.insert('end','Recognized lifecycle spelling: '+n['lifecycle']+'\n','muted')
                for outgoing,e in adj[key]:
                    other=nodes[e['target'] if outgoing else e['source']];arrow='→' if outgoing else '←'
                    start_index=detail.index('end-1c');links.append((start_index,other['id']))
                    detail.insert('end',f"\n{arrow} {e['relation']}  /  {other['label']}\n",'title');detail.insert('end',e['path']+(f":{e['line']}" if e['line'] else '')+'\n'+e['evidence']+'\n','muted')
                if not adj[key]:detail.insert('end','\nNo indexed relationships.')
            else:detail.insert('end','No matching symbols.')
            detail.config(state='disabled')
        def refresh(*args):
            term=query.get().casefold();visible.clear();ls.delete(0,'end')
            for n in nodes.values():
                if kind.get()!='All' and n['kind']!=kind.get():continue
                if term not in (n['label']+' '+n['id']).casefold():continue
                visible.append(n['id']);ls.insert('end',n['kind']+'  |  '+n['label'])
            if visible:ls.selection_set(0)
            selected()
        def follow(event):
            row=int(detail.index(f'@{event.x},{event.y}').split('.')[0]);target=None
            for start_index,key in links:
                if int(start_index.split('.')[0])+1==row:target=key;break
            if target is None:return
            kind.set('All');query.set('');i=visible.index(target);ls.selection_clear(0,'end');ls.selection_set(i);ls.see(i);selected()
        detail.bind('<Double-Button-1>',follow)
        ls.bind('<<ListboxSelect>>',selected);query.trace_add('write',refresh);kind.trace_add('write',refresh);refresh()
        top.graph_filter=query;top.graph_kind=kind;top.graph_list=ls;top.graph_detail=detail
        return top
    def show_audit(self,report):
        top=self.tk.Toplevel(self.parent);top.title('Forge | Source evidence');top.geometry('740x520');top.configure(bg=self.bg)
        self.tk.Label(top,text='SOURCE EVIDENCE  /  STATIC INSPECTION',bg=self.bg,fg='#90ff44',font=('Segoe UI',12,'bold')).pack(anchor='w',padx=16,pady=(12,3))
        self.tk.Label(top,text='Geometry-only edits • unresolved items stay unchanged • no DSP equivalence claim',bg=self.bg,fg='#97a6a0',wraplength=700,justify='left').pack(anchor='w',padx=16,pady=(0,8))
        frame=self.tk.Frame(top,bg=self.bg);frame.pack(fill='both',expand=True,padx=12,pady=(0,12))
        scroll=self.tk.Scrollbar(frame);scroll.pack(side='right',fill='y')
        text=self.tk.Text(frame,bg='#141818',fg='#f0f3ef',wrap='word',font=('Consolas',10),padx=12,pady=12,yscrollcommand=scroll.set);scroll.config(command=text.yview)
        text.pack(side='left',fill='both',expand=True)
        text.tag_configure('heading',foreground='#90ff44',font=('Segoe UI',11,'bold'));text.tag_configure('muted',foreground='#97a6a0')
        def section(name):text.insert('end',name+'\n','heading')
        section('PROJECT INVENTORY')
        for role,count in report['file_counts'].items():text.insert('end',f'{role.replace("_"," ").title():26} {count}\n')
        text.insert('end','\n');section('EDITABLE INTERFACES')
        for editor in report['editors']:
            text.insert('end',editor['path']+'\n');text.insert('end',f'  {editor["editable_controls"]} editable • {len(editor["unresolved_bounds"])} unresolved\n')
            for symbol,binding in editor['literal_parameter_evidence'].items():text.insert('end',f'  {symbol} → {binding}\n')
            if editor['unresolved_bounds']:text.insert('end','  Unresolved: '+', '.join(editor['unresolved_bounds'])+'\n','muted')
        text.insert('end','\n');section('LIKELY AUDIO SOURCE — FILENAME EVIDENCE')
        for path in report['likely_audio_files_filename_evidence_only']:text.insert('end',path+'\n')
        if not report['likely_audio_files_filename_evidence_only']:text.insert('end','None identified by filename.\n','muted')
        text.insert('end','\n');section('PRESERVATION CONTRACT');text.insert('end',report['protection']+'\n'+report['qualification']+'\n','muted')
        text.insert('end','\n');section('ORIGINAL SHA-256');text.insert('end',report['source_zip_sha256']+'\n');text.configure(state='disabled')
        self.tk.Button(top,text='COPY JSON EVIDENCE',command=lambda:(top.clipboard_clear(),top.clipboard_append(json.dumps(report,indent=2,ensure_ascii=False))),bg='#26332a',fg='#90ff44',relief='flat').pack(before=frame,side='bottom',anchor='e',padx=12,pady=(0,10))
        return top
    def changed(self,index,rects):
        return rects!={c['symbol']:c['original'] for c in self.project.editors[index]['controls']}
    def notify(self,msg):self.status.config(text=msg)
    def open(self):
        from tkinter import filedialog,messagebox
        import threading,queue
        if self.loading or getattr(self.app,'busy',False):return
        if self.project and ((self.index is not None and self.changed(self.index,self.rects)) or any(self.changed(i,v[0]) for i,v in self.saved_editors.items() if i!=self.index)) and not messagebox.askyesno('Open another source ZIP?','Current editor changes may be unsaved. Open another ZIP?'):return
        path=filedialog.askopenfilename(filetypes=[('Source ZIP','*.zip')]);
        if not path:return
        self.loading=True;self.notify('Inspecting ZIP as data — no scripts or builds are running');q=queue.Queue()
        def worker():
            try:q.put((inspect_zip(path),None))
            except Exception as exc:q.put((None,str(exc)))
        def poll():
            try:p,error=q.get_nowait()
            except queue.Empty:self.parent.after(60,poll);return
            self.loading=False
            if error:self.notify('Import refused: '+error)
            else:self.load(p)
        threading.Thread(target=worker,daemon=True).start();self.parent.after(60,poll)
    def load(self,project):
        self.project=project;self.editors.delete(0,'end');self.images.delete(0,'end');self.photo=None;self.selected=None;self.rects={};self.mode='layout';self.undo=[];self.redo=[];self.saved_editors={};self.index=None
        for e in project.editors:self.editors.insert('end',PurePosixPath(e['path']).name)
        for i in project.images:self.images.insert('end',('CAPTURE  ' if i['role'].startswith('supplied') else 'ASSET  ')+PurePosixPath(i['path']).name)
        if project.editors:self.editors.selection_set(0);self.select_editor(0)
        else:
            self.notify('No supported layout; browse supplied PNGs. Nothing has been compiled.');self.inspect();self.draw()
            if project.images:self.images.selection_set(0);self.pick_image()
    def pick_editor(self,e=None):
        sel=self.editors.curselection()
        if sel:self.select_editor(sel[0])
    def select_editor(self,index):
        if self.index is not None:self.saved_editors[self.index]=(self.rects,self.undo,self.redo,self.selected)
        self.index=index;self.original_view=False;self.mode='layout';self.photo=None;self.drag=None;self.images.selection_clear(0,'end')
        e=self.project.editors[index];self.rects,self.undo,self.redo,self.selected=self.saved_editors.get(index,({c['symbol']:list(c['rect']) for c in e['controls']},[],[],None));self.notify(f'STATIC RECONSTRUCTION — {e["path"]} • {len(self.rects)} editable bounds • {len(e["skipped"])} ambiguous/skipped');self.inspect();self.draw()
    def pick_image(self,e=None):
        sel=self.images.curselection()
        if not sel or not self.project:return
        i=self.project.images[sel[0]]
        try:
            import base64
            raw=self.project.image(i['path']);p=self.tk.PhotoImage(data=base64.b64encode(raw).decode('ascii'),format='png');self.photo=p;self.mode='image';self.drag=None;self.editors.selection_clear(0,'end');self.inspect();self.notify(i['role'].upper()+' — '+i['path']+' • not a new running-plugin capture');self.draw()
        except Exception as exc:self.notify('Cannot display image: '+str(exc))
    def toggle_original(self):
        if self.mode!='layout' or not self.editor() or self.drag:return
        self.original_view=not self.original_view;self.inspect();self.draw()
    def editor(self):return self.project.editors[self.index] if self.project and self.project.editors else None
    def geom(self):
        e=self.editor();w=max(1,self.canvas.winfo_width());h=max(1,self.canvas.winfo_height());s=max(.01,min((w-36)/e['width'],(h-60)/e['height']));return (w-e['width']*s)/2,32+(h-42-e['height']*s)/2,s
    def draw(self):
        c=self.canvas;c.delete('all');w=max(1,c.winfo_width());h=max(1,c.winfo_height())
        if self.mode=='image' and self.photo:
            from math import ceil
            n=max(1,ceil(max(self.photo.width()/max(1,w-24),self.photo.height()/max(1,h-48))));self.shown=self.photo.subsample(n,n);c.create_image(w/2,h/2+8,image=self.shown);c.create_text(w/2,14,text='SUPPLIED IMAGE  /  NOT LIVE CAPTURE',fill='#90ff44');return
        e=self.editor()
        if not e:c.create_text(w/2,h/2,text='IMPORT A SOURCE ZIP\nNo compiler required',fill='#97a6a0',justify='center');return
        ox,oy,s=self.geom();c.create_text(w/2,14,text=('ORIGINAL' if self.original_view else 'EDITABLE')+' SOURCE RECONSTRUCTION  /  NOT ACTUAL PLUGIN UI',fill='#90ff44',font=('Segoe UI',9,'bold'));c.create_rectangle(ox,oy,ox+e['width']*s,oy+e['height']*s,fill=e.get('background') or '#151b18',outline='#536459')
        for item in e['controls']:
            sym=item['symbol'];x,y,a,b=item['original'] if self.original_view else self.rects[sym];x,y,a,b=ox+x*s,oy+y*s,a*s,b*s;kind=item['kind'];outline='#90ff44' if sym==self.selected else '#536459'
            c.create_rectangle(x,y,x+a,y+b,fill='#202923',outline=outline,width=2 if sym==self.selected else 1)
            if kind=='knob':
                d=min(a*.65,b*.62);cx=x+a/2;cy=y+b*.38;c.create_oval(cx-d/2,cy-d/2,cx+d/2,cy+d/2,fill='#111613',outline='#819187',width=2);c.create_line(cx,cy,cx,cy-d*.4,fill='#90ff44',width=2)
            elif kind=='fader':
                c.create_line(x+a/2,y+b*.12,x+a/2,y+b*.7,fill='#84958a',width=2);c.create_rectangle(x+a*.25,y+b*.38,x+a*.75,y+b*.48,fill='#90ff44',outline='')
            c.create_text(x+a/2,y+b*(.86 if kind in ('knob','fader') else .5),text=item.get('label',sym),fill='#f0f3ef',width=max(1,a-4),font=('Segoe UI',max(9,min(14,int(11*s)))))
    def inspect(self):
        editable=self.mode=='layout' and not self.original_view and self.selected in self.rects
        self.symbol.config(text=self.selected if editable else 'Image view — read only' if self.mode=='image' else 'Select a control')
        self.apply_button.config(state='normal' if editable else 'disabled')
        item=next((c for c in self.editor()['controls'] if c['symbol']==self.selected),None) if editable else None
        self.detail.config(text=(('RECTANGLE DATAFLOW — delta edit' if item['layout']=='rectangle' else 'RESPONSIVE EXPRESSION — delta edit' if item['layout']=='responsive' else 'LITERAL GEOMETRY')+'\n\nParameter: '+(item.get('binding') or 'Not resolved')+'\n\nSource-only preview. No DSP changes.') if item else 'Select a control to inspect source geometry and parameter evidence.')
        for i,e in enumerate(self.fields.values()):
            e.config(state='normal');e.delete(0,'end');e.insert(0,str(self.rects[self.selected][i]) if editable else '');e.config(state='normal' if editable else 'disabled')
    def down(self,event):
        if self.mode!='layout' or self.original_view or not self.editor():return
        ox,oy,s=self.geom();x,y=(event.x-ox)/s,(event.y-oy)/s
        self.selected=next((k for k,r in reversed(list(self.rects.items())) if r[0]<=x<=r[0]+r[2] and r[1]<=y<=r[1]+r[3]),None)
        self.drag=(event.x,event.y,copy.deepcopy(self.rects)) if self.selected else None;self.inspect();self.draw()
    def move(self,event):
        if not self.drag:return
        e=self.editor();_,_,s=self.geom();ex,ey,old=self.drag;x,y,w,h=old[self.selected];self.rects[self.selected]=[max(0,min(e['width']-w,round(x+(event.x-ex)/s))),max(0,min(e['height']-h,round(y+(event.y-ey)/s))),w,h];self.inspect();self.draw()
    def remember(self,old):self.undo=(self.undo+[old])[-32:];self.redo=[]
    def up(self,event=None):
        if self.drag and self.drag[2]!=self.rects:
            try:validate_edits(self.editor(),self.rects);self.remember(self.drag[2])
            except ValueError as exc:self.rects=self.drag[2];self.notify(str(exc));self.inspect();self.draw()
        self.drag=None
    def apply(self):
        if self.mode!='layout' or self.original_view or self.selected not in self.rects:return
        try:
            r=copy.deepcopy(self.rects);r[self.selected]=[int(e.get()) for e in self.fields.values()];validate_edits(self.editor(),r);self.remember(self.rects);self.rects=r;self.draw()
        except ValueError as exc:self.notify(str(exc))
    def do_undo(self):
        if self.mode=='layout' and not self.original_view and self.undo:self.redo.append(self.rects);self.rects=self.undo.pop();self.inspect();self.draw()
    def do_redo(self):
        if self.mode=='layout' and not self.original_view and self.redo:self.undo.append(self.rects);self.rects=self.redo.pop();self.inspect();self.draw()
    def save(self):
        from tkinter import filedialog
        if self.mode!='layout' or not self.editor():return
        p=filedialog.asksaveasfilename(defaultextension='.zip',filetypes=[('Editable geometry and review diff','*.zip')]);
        if p:
            try:save_design(self.project,self.index,self.rects,p);self.notify('Saved edit ZIP and geometry diff. Original project unchanged.')
            except (ValueError,OSError) as exc:self.notify(str(exc))
    def export_edited(self):
        from tkinter import filedialog,messagebox
        if self.loading or self.mode!='layout' or not self.editor():return
        if not messagebox.askyesno('Export edited source copy?','Supported geometry changes from all edited source editors will be copied. The source is uncompiled and untrusted; the original ZIP will not change. Continue?'):return
        dest=filedialog.asksaveasfilename(defaultextension='.zip',filetypes=[('Edited source ZIP','*.zip')])
        if not dest:return
        import threading,queue
        project=self.project;changes={i:copy.deepcopy(v[0]) for i,v in self.saved_editors.items() if self.changed(i,v[0])};changes[self.index]=copy.deepcopy(self.rects);self.loading=True;self.notify('Writing and validating edited source copy (no compilation)');q=queue.Queue()
        def work():
            try:export_sources(project,changes,dest);q.put(None)
            except Exception as exc:q.put(str(exc))
        def poll():
            try:error=q.get_nowait()
            except queue.Empty:self.parent.after(60,poll);return
            self.loading=False;self.notify('Export failed: '+error if error else 'Edited source ZIP saved. Original untouched; no compilation performed.')
        threading.Thread(target=work,daemon=True).start();self.parent.after(60,poll)

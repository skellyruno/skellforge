"""Quick4 compiler-free asset composite v1. No imported code, no native capture.
Standalone CLI and Forge share this implementation. Pillow is optional in Forge.
"""
from __future__ import annotations
import argparse,hashlib,io,json,math,re,stat,unicodedata,zipfile
from pathlib import Path
MAX_IMAGE=32*1024*1024
MAX_PIXELS=20_000_000
MAX_ZIP=256*1024*1024

def digest(b):return hashlib.sha256(b).hexdigest()
def integer(v,lo,hi):
    if type(v)!=int or not lo<=v<=hi:raise ValueError('Invalid integer extent')
    return v
def number(v,lo,hi):
    if type(v) not in (int,float) or not lo<=v<=hi or not math.isfinite(v):raise ValueError('Invalid numeric value')
    return float(v)
def text(v):
    if not isinstance(v,str) or len(v)>128 or any(ord(c)<32 for c in v):raise ValueError('Invalid text')
    return v
def unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise ValueError('Duplicate JSON key: '+k)
        d[k]=v
    return d
def load_json(b):
    if len(b)>256*1024:raise ValueError('Layout exceeds budget')
    return json.loads(b.decode('utf-8'),object_pairs_hook=unique,parse_constant=lambda v: (_ for _ in ()).throw(ValueError('Nonfinite JSON')))
def recover_embedded_png(z,files,root,symbol,validator=None):
    """Recognize only generated JUCE numeric arrays and explicit pointer/size pairs.
    No C++ execution, guessing image contents or extraction to filesystem.
    """
    project=root[:-len('Resources/')]
    sources=[];total=0
    for name,i in sorted(files.items()):
        if not name.startswith(project) or not re.fullmatch(r'BinaryData(?:[0-9]+)?\.(?:cpp|h)',Path(name).name):continue
        if i.file_size>64*1024*1024 or total+i.file_size>96*1024*1024 or i.file_size>max(1,i.compress_size)*1000:raise ValueError('BinaryData source exceeds recovery budget')
        with z.open(i) as f:raw=f.read(i.file_size+1)
        if len(raw)!=i.file_size:raise ValueError('Invalid BinaryData source')
        total+=len(raw);sources.append((name,raw))
    sym=symbol.encode('ascii');aliases=[];sizes=[]
    for name,raw in sources:
        # Standard Projucer layout: const char* face_png = (const char*) temp_binary_data_0;
        aliases.extend(re.findall(rb'(?m)^\s*const char\s*\*\s*'+sym+rb'\s*=\s*\(const char\*\)\s*(temp_binary_data_[0-9]+)\s*;',raw))
        sizes.extend(re.findall(rb'(?m)^\s*(?:static\s+)?const int\s+'+sym+rb'Size\s*=\s*([0-9]{1,9})\s*;',raw))
    if len(aliases)!=1 or not sizes or len(set(sizes))!=1:raise ValueError('Missing or ambiguous BinaryData binding: '+symbol)
    size=int(sizes[0]);integer(size,33,MAX_IMAGE);matches=[]
    for name,raw in sources:
        for body in re.findall(rb'(?m)^\s*static const unsigned char\s+'+aliases[0]+rb'\[\]\s*=\s*\{([^}]+)\}\s*;',raw):matches.append((name,body))
    if len(matches)!=1:raise ValueError('Missing or ambiguous BinaryData array: '+symbol)
    name,body=matches[0];out=bytearray()
    # Stream tokens so a large generated array does not create millions of strings.
    token=re.compile(rb'\s*([0-9]{1,3})\s*(?:,|$)');pos=0
    while pos<len(body):
        if len(body)-pos<32 and not body[pos:].strip():break
        m=token.match(body,pos)
        if not m:raise ValueError('Nonliteral BinaryData token')
        v=int(m[1]);integer(v,0,255);out.append(v);pos=m.end()
        if len(out)>size+2:raise ValueError('BinaryData exceeds declared size')
    if len(out)<size or any(out[size:]):raise ValueError('BinaryData size/padding mismatch')
    result=bytes(out[:size]);(validator or png)(result);return name+'#'+symbol,result

def read_zip(path,*,embedded_validator=None):
    path=Path(path)
    if path.stat().st_size>MAX_ZIP:raise ValueError('Archive too large')
    with zipfile.ZipFile(path) as z:
        infos=z.infolist();seen=set();files={}
        if len(infos)>12000 or sum(i.file_size for i in infos)>512*1024*1024:raise ValueError('Archive exceeds budget')
        for i in infos:
            n=i.filename;parts=n.rstrip('/').split('/');key=unicodedata.normalize('NFC',n.rstrip('/')).casefold()
            if key in seen or any(p in ('','.','..') or p.rstrip(' .')!=p or any(ch in p for ch in '<>"|?*') for p in parts) or '\\' in n or ':' in n or any(ord(c)<32 for c in n):raise ValueError('Unsafe or duplicate archive entry')
            seen.add(key)
            if i.flag_bits&1 or stat.S_IFMT(i.external_attr>>16) not in (0,stat.S_IFREG,stat.S_IFDIR):raise ValueError('Special or encrypted archive entry')
            if not i.is_dir():files[n]=i
        configs=[n for n in files if n.endswith('Resources/presets.json') and (n=='Resources/presets.json' or n.endswith('/Resources/presets.json'))]
        if len(configs)!=1:raise ValueError('Expected one Resources/presets.json; ambiguous or unsupported asset profile')
        root=configs[0][:-len('presets.json')];names=[configs[0],root+'face.png',root+'knobs.png']
        result=[]
        for n,limit in zip(names,(256*1024,MAX_IMAGE,MAX_IMAGE)):
            i=files.get(n)
            if i is None and n in (root+'face.png',root+'knobs.png'):
                recovered,b=recover_embedded_png(z,files,root,Path(n).stem+'_png',embedded_validator);names[len(result)]=recovered;result.append(b);continue
            if i is None or i.file_size>limit or i.file_size>max(1,i.compress_size)*1000:raise ValueError('Missing or oversized asset: '+n)
            with z.open(i) as f:b=f.read(limit+1)
            if len(b)!=i.file_size or len(b)>limit:raise ValueError('Invalid archive entry')
            result.append(b)
        return names,result

def png(b):
    from PIL import Image
    if len(b)>MAX_IMAGE or len(b)<33 or b[:8]!=b'\x89PNG\r\n\x1a\n':raise ValueError('Expected bounded PNG')
    with Image.open(io.BytesIO(b),formats=['PNG']) as im:
        if im.width>8192 or im.height>8192 or im.width*im.height>MAX_PIXELS or getattr(im,'n_frames',1)!=1:raise ValueError('Unsupported image dimensions/animation')
        im.load();return im.convert('RGBA')
def composite(config,face_bytes,knobs_bytes,values=None):
    """Supported profile matches supplied generator's face/atlas/angle convention.
    Only documented source assets and geometry are reproduced. Custom overlays
    are explicitly not inferred. Values are preview-only, not DSP operations.
    """
    from PIL import Image,ImageDraw,ImageFont,ImageChops
    if not isinstance(config,dict):raise ValueError('Expected layout object')
    c=config['canvas'];a=config['knobs_atlas']
    w=integer(c['width'],1,4096);fh=integer(c['face_height'],1,4096);hh=integer(c.get('header_height',46),0,512);ft=integer(c.get('footer_height',44),0,512);scale=integer(c.get('scale',3),1,4)
    h=fh+hh+ft
    if h>4096 or w*h>MAX_PIXELS:raise ValueError('Canvas too large')
    frames=integer(a['frames'],1,512);cols=integer(a['cols'],1,frames);size=integer(a['frame_size'],1,1024)
    face=png(face_bytes);knobs=png(knobs_bytes)
    if face.size!=(w*scale,fh*scale) or knobs.size!=(cols*size,math.ceil(frames/cols)*size):raise ValueError('Asset dimensions disagree with declared layout')
    params=config['parameters'];values={} if values is None else values
    if not isinstance(params,list) or len(params)>128 or not isinstance(values,dict):raise ValueError('Invalid parameter list')
    canvas=Image.new('RGBA',(w,h),(14,15,14,255));canvas.alpha_composite(face.resize((w,fh),Image.Resampling.LANCZOS),(0,hh));d=ImageDraw.Draw(canvas)
    # Header/footer gradients follow the supplied preview convention. Other
    # painted overlays are not assumed from the source or recreated as facts.
    for y in range(hh):
        v=int(24-11*y/max(1,hh-1));d.line((0,y,w-1,y),fill=(v,v+1,v,255))
    for y in range(ft):
        v=int(18-9*y/max(1,ft-1));d.line((0,hh+fh+y,w-1,hh+fh+y),fill=(v,v+1,v,255))
    ids=set();records=[];warnings=['Declared overlays are approximations; custom C++ paint, native fonts, antialiasing and runtime behavior are unverified.']
    brand=config.get('brand',{});accent_text=brand.get('accent','#90ff44')
    import re
    if not isinstance(accent_text,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',accent_text):raise ValueError('Invalid accent')
    accent=tuple(int(accent_text[i:i+2],16) for i in (1,3,5))
    try:font=ImageFont.truetype('DejaVuSans-Bold.ttf',11)
    except OSError:font=ImageFont.load_default()
    toolbar=config.get('toolbar',{});buttons=toolbar.get('buttons',[])
    if not isinstance(buttons,list) or len(buttons)>32:raise ValueError('Invalid toolbar')
    x0=8
    if hh>=24:
        for item in buttons:
            item=text(item);label=text(toolbar.get('preset_name','Default')) if item=='PRESET' else item
            bw=270 if item=='PRESET' else 27 if len(item)==1 else max(55,len(item)*8+22)
            if x0+bw>w:warnings.append('Toolbar exceeds width');break
            d.rounded_rectangle((x0,9,x0+bw,hh-9),radius=3,fill=(24,26,25),outline=accent if item=='IN' else (47,51,48));d.text((x0+bw/2,hh/2),label,font=font,anchor='mm',fill=(212,218,211));x0+=bw+5
        title=text(brand.get('name',''));subtitle=text(brand.get('subtitle',''));caption=' | '.join(v for v in (title,subtitle) if v)
        if caption and x0+d.textlength(caption,font=font)+12<w:d.text((w-12,hh/2),caption,font=font,anchor='rm',fill=accent)
    footer=config.get('footer',{});meters=footer.get('meters',[])
    if not isinstance(meters,list) or len(meters)>12:raise ValueError('Invalid meter list')
    if ft>=20:
        mid=hh+fh+ft/2;d.text((12,mid),text(footer.get('status_text','')),anchor='lm',font=font,fill=(207,214,206));mx=336
        for m in meters:
            v=number(m['value_db'],-200,200);peak=number(m['peak_db'],-200,200);label=text(m['label'])
            if mx+200>w:warnings.append('Declared footer meters exceed width');break
            d.text((mx,mid),label,anchor='lm',font=font,fill=(140,150,141));lit=round(max(0,min(1,v/18))*12);pk=round(max(0,min(1,peak/18))*12)-1
            for j in range(12):
                col=accent if j<lit else (170,190,175) if j==pk else (22,29,23);d.rectangle((mx+30+j*8,mid-3,mx+36+j*8,mid+4),fill=col)
            d.text((mx+132,mid),f'{v:.1f} dB',anchor='lm',font=font,fill=(207,214,206));mx+=220
        if mx+106<=w:
            for dx,label,col,on in [(0,'SIG',accent,footer.get('sig_led',False)),(54,'CLIP',(224,72,43),footer.get('clip_led',False))]:
                x=mx+dx+5;d.ellipse((x-4,mid-4,x+4,mid+4),fill=col if on is True else (24,27,25),outline=(63,69,64));d.text((x+9,mid),label,anchor='lm',font=font,fill=(140,150,141))
            mx+=110
        right=text(footer.get('right_caption',''))
        if right and mx+d.textlength(right,font=font)+15<w:d.text((w-12,mid),right,anchor='rm',font=font,fill=(140,150,141))
    leds=config.get('leds',[])
    if not isinstance(leds,list) or len(leds)>128:raise ValueError('Invalid LED list')
    for led in leds:
        x=number(led['x'],0,w);y=hh+number(led['y'],0,fh);col=accent if led.get('on',True) is True else tuple(v//5 for v in accent)
        d.ellipse((x-2,y-2,x+10,y+10),fill=(78,84,79),outline=(14,16,14));d.ellipse((x,y,x+8,y+8),fill=col)
    vu=config.get('vu_meter',{})
    if vu.get('enabled',False) is True:
        vx=number(vu['x'],0,w);vy=hh+number(vu['y'],0,fh);vw=number(vu['width'],8,w);vh=number(vu['height'],8,fh)
        if vx+vw>w or vy+vh>hh+fh:raise ValueError('VU outside face')
        px,py=vx+vw/2,vy+vh*1.25;angle=math.radians(number(vu.get('needle_deg',-14),-180,180));nx=px+math.sin(angle)*vh*1.05;ny=py-math.cos(angle)*vh*1.05
        clip=Image.new('L',(w,h));ImageDraw.Draw(clip).rounded_rectangle((vx+2,vy+2,vx+vw-2,vy+vh-2),radius=8,fill=255)
        layer=Image.new('RGBA',(w,h));nd=ImageDraw.Draw(layer);nd.line((px,py,nx,ny),fill=(18,24,17,255),width=2);nd.line((nx-math.sin(angle)*6,ny+math.cos(angle)*6,nx,ny),fill=(204,53,29,255),width=2)
        layer.putalpha(ImageChops.multiply(layer.getchannel('A'),clip));canvas.alpha_composite(layer);d=ImageDraw.Draw(canvas)
    for p in params:
        ident=text(p['id']);x=number(p['x'],0,w);y=number(p['y'],0,fh);s=number(p['size'],1,512)
        if not ident or ident in ids:raise ValueError('Missing/duplicate parameter ID')
        ids.add(ident)
        if ident=='bypass':
            warnings.append('Skipped separately rendered bypass: '+ident);continue
        if p.get('toggle') is True:
            v=number(values.get(ident,p.get('default',0)),0,1)
            if v not in (0,1):raise ValueError('Toggle state must be 0 or 1')
            cy=hh+y+3.5;direction=-1 if v else 1
            if x<7 or x+7>w or cy-13<hh or cy+13>hh+fh:raise ValueError('Toggle outside face')
            d.polygon([(x+math.cos(math.pi/6+i*math.pi/3)*6.6,cy+math.sin(math.pi/6+i*math.pi/3)*6.6) for i in range(6)],fill=(84,90,85),outline=(14,16,14));d.ellipse((x-4,cy-4,x+4,cy+4),fill=(54,59,55));d.line((x,cy,x,cy+direction*10),fill=(178,186,177),width=4);d.ellipse((x-2.3,cy+direction*10-2.3,x+2.3,cy+direction*10+2.3),fill=(232,238,231));records.append({'id':ident,'value':v,'kind':'toggle','rect':[round(x-7),round(cy-13),14,26]});continue
        lo=number(p.get('min',0),-1e12,1e12);hi=number(p.get('max',1),-1e12,1e12)
        if hi<=lo:raise ValueError('Invalid parameter range: '+ident)
        v=number(values.get(ident,p.get('default',lo)),lo,hi);start=number(p.get('start',-135),-3600,3600);end=number(p.get('end',135),-3600,3600)
        angle=start+(v-lo)/(hi-lo)*(end-start);frame=round((angle/360*frames)%frames)%frames
        ext=round(s*88/64);dx=round(x-ext/2);dy=round(hh+y-ext/2)
        if dx<0 or dy<hh or dx+ext>w or dy+ext>hh+fh:raise ValueError('Knob outside face: '+ident)
        fx=(frame%cols)*size;fy=(frame//cols)*size
        sprite=knobs.crop((fx,fy,fx+size,fy+size)).resize((ext,ext),Image.Resampling.LANCZOS)
        canvas.alpha_composite(sprite,(dx,dy));records.append({'id':ident,'value':v,'frame':frame,'rect':[dx,dy,ext,ext]})
    if set(values)-ids:raise ValueError('Unknown preview parameter')
    if not records:warnings.append('No supported controls rendered.')
    out=io.BytesIO();canvas.convert('RGB').save(out,format='PNG')
    return out.getvalue(),{'schema':1,'capture_kind':'asset-composite','native_capture':False,'runtime_verified':False,'profile':'face-atlas-linear-angle-v1','dimensions':[w,h],'face_sha256':digest(face_bytes),'atlas_sha256':digest(knobs_bytes),'controls':records,'warnings':warnings,'png_sha256':digest(out.getvalue())}
def render_zip(path,values=None):
    path=Path(path)
    def archive_digest():
        h=hashlib.sha256()
        with path.open('rb') as f:
            for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
        return h.hexdigest()
    if path.stat().st_size>MAX_ZIP:raise ValueError('Archive too large')
    before=archive_digest();names,parts=read_zip(path);result,report=composite(load_json(parts[0]),*parts[1:],values=values)
    if archive_digest()!=before:raise ValueError('Archive changed during rendering')
    report['source_zip_sha256']=before;report['inputs']=dict(zip(names,map(digest,parts)));return result,report

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source_zip',type=Path);p.add_argument('output',type=Path);p.add_argument('--values',type=Path);a=p.parse_args()
    values=load_json(a.values.read_bytes()) if a.values else None
    result,report=render_zip(a.source_zip,values);manifest=a.output.with_suffix('.preview.json')
    if a.output.exists() or manifest.exists():raise FileExistsError('Refusing to overwrite output')
    with a.output.open('xb') as f:f.write(result)
    with manifest.open('x',encoding='utf-8') as f:json.dump(report,f,indent=2,allow_nan=False)
    print(json.dumps(report,indent=2))
if __name__=='__main__':main()

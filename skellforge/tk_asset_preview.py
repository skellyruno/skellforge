"""Dependency-free, bounded Tk asset preview. Nearest sampling, simplified overlays.
No native capture or pixel-equivalence claim. Tk decoder only sees sanitized PNGs.
"""
from __future__ import annotations
import base64, math, struct, zlib, re, hashlib
from . import quick4_asset_preview as qp
from .studio_zip_import import archive_sha

def png_rgb(raw):
    """Restricted noninterlaced RGB/RGBA PNG. Strip unneeded ancillary chunks.
    Bound decoded IDAT size and verify all chunk CRCs before Tk loads it.
    """
    if len(raw)>qp.MAX_IMAGE or raw[:8]!=b'\x89PNG\r\n\x1a\n':raise ValueError('Expected bounded PNG')
    pos=8;w=h=0;idat=[];out=[raw[:8]];count=0;ended=False;channels=0
    while pos<len(raw):
        count+=1
        if count>8192 or pos+12>len(raw):raise ValueError('PNG chunk limit')
        n,kind=struct.unpack_from('>I4s',raw,pos);end=pos+12+n
        if end>len(raw) or zlib.crc32(raw[pos+4:end-4])!=struct.unpack_from('>I',raw,end-4)[0]:raise ValueError('PNG chunk integrity')
        data=raw[pos+8:end-4]
        if kind==b'IHDR':
            if pos!=8 or n!=13:raise ValueError('PNG header')
            w,h,depth,typ,comp,filt,interlace=struct.unpack('>IIBBBBB',data)
            if not 1<=w<=8192 or not 1<=h<=8192 or w*h>qp.MAX_PIXELS or depth!=8 or typ not in (2,6) or comp or filt or interlace:raise ValueError('Fallback supports bounded noninterlaced RGB/RGBA8 PNG only')
            channels=3 if typ==2 else 4;out.append(raw[pos:end])
        elif kind==b'IDAT':
            if not w:raise ValueError('PNG header missing')
            idat.append(data);out.append(raw[pos:end])
        elif kind==b'IEND':
            if n or end!=len(raw) or not idat:raise ValueError('PNG termination')
            out.append(raw[pos:end]);ended=True;break
        elif kind in (b'acTL',b'fcTL',b'fdAT',b'tRNS') or not kind[0]&32:
            raise ValueError('Unsupported PNG feature')
        pos=end
    if not ended:raise ValueError('Missing PNG end')
    expected=h*(1+w*channels);d=zlib.decompressobj();decoded=d.decompress(b''.join(idat),expected+1)
    if len(decoded)!=expected or not d.eof or d.unused_data or d.unconsumed_tail:raise ValueError('PNG decoded size mismatch')
    stride=1+w*channels
    if any(decoded[i]>4 for i in range(0,len(decoded),stride)):raise ValueError('PNG row filter')
    return b''.join(out),(w,h)

def prepare(path,values=None):
    before=archive_sha(path);names,parts=qp.read_zip(path,embedded_validator=png_rgb);cfg=qp.load_json(parts[0]);face,fs=png_rgb(parts[1]);atlas,ats=png_rgb(parts[2]);c=cfg['canvas'];a=cfg['knobs_atlas'];w=qp.integer(c['width'],1,4096);fh=qp.integer(c['face_height'],1,4096);hh=qp.integer(c.get('header_height',46),0,512);ft=qp.integer(c.get('footer_height',44),0,512);h=fh+hh+ft;scale=qp.integer(c.get('scale',3),1,4)
    frames=qp.integer(a['frames'],1,512);cols=qp.integer(a['cols'],1,frames);size=qp.integer(a['frame_size'],1,1024)
    if h>4096 or w*h>4_000_000 or fs!=(w*scale,fh*scale) or ats!=(cols*size,math.ceil(frames/cols)*size):raise ValueError('Asset dimensions disagree with layout or fallback budget')
    values={} if values is None else values;params=cfg['parameters'];records=[];ids=set();pixels=0
    if not isinstance(params,list) or len(params)>128 or not isinstance(values,dict):raise ValueError('Invalid parameter list')
    for p in params:
        ident=qp.text(p['id']);x=qp.number(p['x'],0,w);y=qp.number(p['y'],0,fh);s=qp.number(p['size'],1,512)
        if not ident or ident in ids:raise ValueError('Missing/duplicate parameter ID')
        ids.add(ident)
        if ident=='bypass':continue
        if p.get('toggle') is True:
            v=qp.number(values.get(ident,p.get('default',0)),0,1);cy=hh+y+3.5
            if v not in (0,1) or x<7 or x+7>w or cy-13<hh or cy+13>hh+fh:raise ValueError('Invalid toggle')
            records.append({'id':ident,'kind':'toggle','value':v,'rect':[round(x-7),round(cy-13),14,26]});continue
        lo=qp.number(p.get('min',0),-1e12,1e12);hi=qp.number(p.get('max',1),-1e12,1e12)
        if hi<=lo:raise ValueError('Invalid parameter range')
        v=qp.number(values.get(ident,p.get('default',lo)),lo,hi);start=qp.number(p.get('start',-135),-3600,3600);end=qp.number(p.get('end',135),-3600,3600);angle=start+(v-lo)/(hi-lo)*(end-start);frame=round((angle/360*frames)%frames)%frames
        ext=round(s*88/64);dx=round(x-ext/2);dy=round(hh+y-ext/2);pixels+=ext*ext
        if dx<0 or dy<hh or dx+ext>w or dy+ext>hh+fh or pixels>250000:raise ValueError('Knob outside face or fallback pixel budget')
        records.append({'id':ident,'kind':'knob','value':v,'frame':frame,'rect':[dx,dy,ext,ext]})
    if set(values)-ids or archive_sha(path)!=before:raise ValueError('Unknown value or changed archive')
    accent=cfg.get('brand',{}).get('accent','#90ff44')
    if not isinstance(accent,str) or not re.fullmatch('#[0-9a-fA-F]{6}',accent):raise ValueError('Invalid accent')
    report={'schema':1,'capture_kind':'asset-composite-tk-nearest','native_capture':False,'runtime_verified':False,'dimensions':[w,h],'inputs':dict(zip(names,map(qp.digest,parts))),'source_zip_sha256':before,'controls':records,'warnings':['Nearest-neighbor asset sampling; simplified toolbar, footer and toggles. Custom paint, meters and live interaction not reconstructed.']}
    return cfg,face,atlas,report

def show(parent,result):
    import tkinter as tk
    cfg,face,atlas,report=result;c=cfg['canvas'];a=cfg['knobs_atlas'];w,h=report['dimensions'];fh=c['face_height'];hh=c.get('header_height',46);ft=c.get('footer_height',44);scale=c.get('scale',3);size=a['frame_size'];cols=a['cols'];accent=cfg.get('brand',{}).get('accent','#90ff44')
    top=tk.Toplevel(parent);top.title('Quick4 | Offline Tk asset preview');top.configure(bg='#090b0b');top.geometry(f'{min(w+32,1300)}x{min(h+125,800)}')
    try:
        tk.Label(top,text='OFFLINE ASSET PREVIEW  /  TK FALLBACK',bg='#090b0b',fg='#90ff44',font=('Segoe UI',13,'bold')).pack(anchor='w',padx=12,pady=(8,2))
        tk.Label(top,text='Original assets • nearest sampling • simplified overlays • not a live plugin',bg='#090b0b',fg='#97a6a0').pack(anchor='w',padx=12,pady=(0,8))
        body=tk.Frame(top,bg='#090b0b');body.pack(fill='both',expand=True,padx=8,pady=4);body.grid_rowconfigure(0,weight=1);body.grid_columnconfigure(0,weight=1)
        canvas=tk.Canvas(body,bg='#101313',highlightthickness=0,scrollregion=(0,0,w,h));canvas.grid(row=0,column=0,sticky='nsew');sx=tk.Scrollbar(body,orient='horizontal',command=canvas.xview);sx.grid(row=1,column=0,sticky='ew');sy=tk.Scrollbar(body,command=canvas.yview);sy.grid(row=0,column=1,sticky='ns');canvas.configure(xscrollcommand=sx.set,yscrollcommand=sy.set)
        orig=tk.PhotoImage(master=top,data=base64.b64encode(face),format='png');sheet=tk.PhotoImage(master=top,data=base64.b64encode(atlas),format='png');panel=orig.subsample(scale,scale);images=[panel,sheet,orig];canvas.create_image(0,hh,image=panel,anchor='nw')
        canvas.create_rectangle(0,0,w,hh,fill='#1a1d1b',outline='');canvas.create_rectangle(0,hh+fh,w,h,fill='#141715',outline='')
        if hh>=20:canvas.create_text(12,hh/2,anchor='w',text=qp.text(cfg.get('brand',{}).get('name','')),fill=accent,font=('Segoe UI',12,'bold'));canvas.create_text(w-12,hh/2,anchor='e',text='OFFLINE / DEFAULT',fill='#bbc8bd',font=('Segoe UI',9))
        if ft>=20:canvas.create_text(12,hh+fh+ft/2,anchor='w',text=qp.text(cfg.get('footer',{}).get('status_text','')),fill='#bbc8bd',font=('Segoe UI',10))
        for r in report['controls']:
            x,y,ew,eh=r['rect']
            if r['kind']=='toggle':
                cx=x+7;cy=y+13;dy=-10 if r['value'] else 10;canvas.create_oval(cx-7,cy-7,cx+7,cy+7,fill='#515853',outline='#101313');canvas.create_line(cx,cy,cx,cy+dy,fill='#cdd5ce',width=4);continue
            fx=(r['frame']%cols)*size;fy=(r['frame']//cols)*size;im=tk.PhotoImage(master=top,width=ew,height=eh)
            # Exact nearest-neighbor coordinate mapping; Tk copy preserves alpha.
            call=im.tk.call
            for j in range(eh):
                py=fy+min(size-1,((2*j+1)*size)//(2*eh))
                for i in range(ew):
                    px=fx+min(size-1,((2*i+1)*size)//(2*ew))
                    call(im.name,'copy',sheet.name,'-from',px,py,px+1,py+1,'-to',i,j,'-compositingrule','set')
            images.append(im);canvas.create_image(x,y,image=im,anchor='nw')
        top.preview_images=images;top.preview_report=report;top.preview_canvas=canvas
        return top
    except Exception:
        top.destroy();raise

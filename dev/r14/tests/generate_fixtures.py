"""Generate deterministic synthetic fixtures for consolidated Forge tests only."""
import io, json, zipfile
from pathlib import Path
from PIL import Image, ImageDraw
from skellforge import shared_contract as sc

def png(image):
    buf=io.BytesIO(); image.save(buf, format='PNG'); return buf.getvalue()

def generate(root):
    root=Path(root)
    face=png(Image.new('RGB',(3576,990),(24,29,27)))
    atlas=Image.new('RGBA',(32,32)); draw=ImageDraw.Draw(atlas)
    for i,color in enumerate(('red','green','blue','yellow')):
        x,y=16*(i%2),16*(i//2);draw.rectangle((x,y,x+15,y+15),fill=color)
    knobs=png(atlas)
    names=['power','input','gain','compress','threshold','attack','release','eq','lowPeak','midDip','highPeak','output']
    params=[]
    for i,name in enumerate(names):
        p=dict(id=name,name=name,x=90+(i%6)*190,y=80+(i//6)*160,size=36,min=0,max=10,default=5,start=-135,end=135)
        if name in ('power','compress','eq'):p.update(toggle=True,default=1)
        if name=='gain':p.update(min=40,max=60,default=45)
        if name=='attack':p.update(max=4,default=2)
        params.append(p)
    config=dict(canvas=dict(width=1192,face_height=330,header_height=46,footer_height=44,scale=3),knobs_atlas=dict(frames=4,cols=2,frame_size=16),parameters=params)
    examples=root/'examples'; assets=root/'demo_assets'
    for folder in (examples/'shared',examples/'computational',assets):folder.mkdir(parents=True,exist_ok=True)
    (assets/'face.png').write_bytes(face)
    p=examples/'asset_demo.zip'
    with zipfile.ZipFile(p,'x',compression=zipfile.ZIP_STORED) as z:
        for name,data in {'Resources/face.png':face,'Resources/knobs.png':knobs,'Resources/presets.json':json.dumps(config,sort_keys=True),'Source/Processor.cpp':'double gain(double x,double g) { const double y=x*g; return y+0.0; }\n'}.items():
            info=zipfile.ZipInfo('Demo/'+name,date_time=(2020,1,1,0,0,0));z.writestr(info,data)
    doc=sc.build(p);sc.write(examples/'shared/contract.json',doc)
    nodes=[dict(id='x',op='sample'),dict(id='g',op='parameter',ref='gain'),dict(id='old',op='state',ref='memory'),dict(id='quarter',op='const',value=.25),dict(id='half',op='const',value=.5)]
    for name,op,a,b in [('gainA','mul','x','g'),('gainB','mul','x','g'),('sum','add','gainA','gainB'),('avg','mul','sum','half'),('feedback','mul','old','quarter'),('output','add','avg','feedback'),('dead','mul','g','quarter')]:nodes.append(dict(id=name,op=op,args=[a,b]))
    sc.write(examples/'computational/graph.json',dict(schema='skell.computation/1',core_sha256=doc['core_sha256'],nodes=nodes,output='output',states={'memory':0.},updates={'memory':'output'}))
if __name__=='__main__':
    import sys
    generate(sys.argv[1])

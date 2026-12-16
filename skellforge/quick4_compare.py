"""Compare aligned PNGs without resizing; hashes prove identity, not capture provenance."""
from . import quick4_asset_preview as qp
from PIL import ImageChops,Image,ImageStat
import io

def compare(preview,manifest,reference,reference_kind='supplied-image'):
    if reference_kind not in ('supplied-image','asset-composite','claimed-native-capture'):raise ValueError('Unknown reference kind')
    if manifest.get('capture_kind')!='asset-composite' or manifest.get('native_capture') is not False or manifest.get('png_sha256')!=qp.digest(preview):raise ValueError('Preview manifest mismatch')
    a=qp.png(preview);b=qp.png(reference)
    if a.size!=b.size or list(a.size)!=manifest.get('dimensions'):raise ValueError('Images must have equal declared dimensions; no hidden resampling')
    d=ImageChops.difference(a.convert('RGB'),b.convert('RGB'))
    def stats(im):
        w,h=im.size;stat=ImageStat.Stat(im);channels=im.split();m=ImageChops.lighter(ImageChops.lighter(channels[0],channels[1]),channels[2]);hist=m.histogram()
        return {'pixels':w*h,'changed_pixels':w*h-hist[0],'mean_absolute_channel_error':sum(stat.mean)/3,'maximum_channel_error':max(x[1] for x in stat.extrema)}
    regions=[];ids=set()
    for c in manifest.get('controls',[]):
        ident=c['id'];x,y,w,h=c['rect'];
        if ident in ids or any(type(v)!=int for v in (x,y,w,h)) or w<=0 or h<=0 or x<0 or y<0 or x+w>a.width or y+h>a.height:raise ValueError('Invalid control region')
        ids.add(ident);regions.append({'id':ident,'rect':[x,y,w,h],**stats(d.crop((x,y,x+w,y+h)))})
    raw=io.BytesIO();d.save(raw,format='PNG');return raw.getvalue(),{'schema':'quick4.aligned-pixel-comparison/1','preview_sha256':qp.digest(preview),'reference_sha256':qp.digest(reference),'reference_kind':reference_kind,'native_capture_verified':False,'qualification':'pixel comparison only; reference provenance and matching runtime state must be verified separately','dimensions':list(a.size),'global':stats(d),'controls':regions}

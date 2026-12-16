"""Generate public synthetic cross-language layout test fixtures (not user data)."""
from pathlib import Path
import struct
import sys
from skellforge.studio_wizard import compile_idea,authored_layout
from skellforge.visual_appearance import PRESETS,FONTS,with_appearance,preset
from skellforge.visual_layout_abi import encode_layout
from skellforge.studio_instant_vst3 import graph_contract

def generate(root):
    root=Path(root);root.mkdir(exist_ok=True)
    ideas=('Build a plugin with compressor and saturation','Design: soft clip with drive 3','Unified: spectral: reduce muddiness; signal: soft clip with drive 2')
    for i,idea in enumerate(ideas):
        session=compile_idea(idea);manifest,_,_=graph_contract(session);doc=authored_layout(session,'RELIC','Native design',800,500)
        ids=[p['id'] for p in manifest['parameters']];prefix=struct.pack('<I',len(ids))+struct.pack('<'+'I'*len(ids),*ids)
        for j,style in enumerate(PRESETS):
            styled=with_appearance(doc,preset(style,FONTS[j%3]));(root/f'{i}-{j}.bin').write_bytes(prefix+encode_layout(styled,manifest,session.spec['product_uuid']))
        (root/f'{i}-legacy.bin').write_bytes(prefix+encode_layout(doc,manifest,session.spec['product_uuid']))
if __name__=='__main__':generate(sys.argv[1])

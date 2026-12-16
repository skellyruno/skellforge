"""Bounded, versioned Studio layout resource; no DSP or host-state changes."""
from __future__ import annotations
import re
import struct
import uuid
import zlib

ABI = 'SKFGUI01'
RESOURCE = 'visual.skellui'
HEADER = struct.Struct('<8sHHHH32s16s')
RECORD = struct.Struct('<BBHIHHHH192s')
KINDS = {'knob': 1, 'fader': 2, 'label': 3}


def contract_fingerprint(manifest):
    """One read-only identity across legacy and unified manifests; no state migration."""
    values=[manifest[k] for k in ('host_state_fingerprint','state_fingerprint') if k in manifest]
    if not values or any(not isinstance(v,str) or re.fullmatch('[0-9a-fA-F]{64}',v) is None for v in values) or any(v!=values[0] for v in values):
        raise ValueError('Missing, malformed or conflicting state fingerprint')
    return values[0]


def encode_layout(doc, manifest, product_uuid):
    """Encode only the existing validated Studio schema, independently rechecked.

    Preserve exact coordinates, stacking, labels and host parameter IDs. IDs
    are never inferred from array positions. Layout does not affect graph/state.
    """
    def require(ok, message):
        if not ok:
            raise ValueError(message)
    require(isinstance(doc, dict) and set(doc) == {'schema','fingerprint','width','height','components'}, 'Invalid layout fields')
    require(type(doc['schema']) is int and doc['schema'] == 1, 'Unknown layout schema')
    fp = contract_fingerprint(manifest)
    require(isinstance(fp, str) and re.fullmatch('[0-9a-fA-F]{64}', fp) is not None and doc['fingerprint'] == fp, 'Layout contract mismatch')
    uid = uuid.UUID(product_uuid)
    require(uid.int != 0, 'Invalid product UUID')
    if 'product_uuid' in manifest:
        require(uuid.UUID(manifest['product_uuid']) == uid, 'Product identity mismatch')
    ids = [p['id'] for p in manifest['parameters']]
    require(len(ids) == len(set(ids)) and all(type(i) is int and 0 <= i <= 0xffffffff for i in ids), 'Invalid parameter contract')
    w, h, components = doc['width'], doc['height'], doc['components']
    require(type(w) is int and type(h) is int and 240 <= w <= 2048 and 160 <= h <= 2048, 'Invalid canvas')
    require(isinstance(components, list) and len(components) <= 64, 'Invalid component count')
    out = bytearray(HEADER.pack(ABI.encode(), w, h, len(components), 0, bytes.fromhex(fp), uid.bytes))
    seen = set()
    for c in components:
        require(isinstance(c, dict) and set(c) == {'id','kind','param','text','x','y','w','h'}, 'Invalid component fields')
        key, kind, param, label = (c[k] for k in ('id','kind','param','text'))
        require(isinstance(key,str) and re.fullmatch(r'control-[1-9][0-9]{0,5}',key) and key not in seen, 'Invalid component ID')
        seen.add(key)
        require(isinstance(kind,str) and kind in KINDS, 'Unknown component kind')
        require(isinstance(label,str) and len(label)<=48 and all(ord(ch)>=32 and not 0xD800<=ord(ch)<=0xDFFF for ch in label), 'Invalid component label')
        require((param is None) if kind=='label' else (type(param) is int and param in ids), 'Invalid parameter binding')
        x,y,cw,ch = (c[k] for k in ('x','y','w','h'))
        require(all(type(v) is int for v in (x,y,cw,ch)) and min(x,y)>=0 and min(cw,ch)>=24 and x+cw<=w and y+ch<=h, 'Component outside canvas')
        text = label.encode('utf-16-le')
        out += RECORD.pack(KINDS[kind],0,len(text)//2,0 if param is None else param,x,y,cw,ch,text)
    out += struct.pack('<I',zlib.crc32(out))
    return bytes(out)


def export_resource(doc, manifest, product_uuid, pack, kit):
    """Never send a layout to an old adapter that silently ignores it."""
    if kit.get('visual_layout_abi') != ABI:
        raise ValueError('Installed native kit does not support designed layouts; use a qualified SKFGUI01 kit or regular VST3 export.')
    if kit.get('visual_layout_graphs') != ['SKFGPK01'] or pack[:8] != b'SKFGPK01':
        raise ValueError('Designed export is qualified for generic EQ/compressor/saturation graphs only; use Layout Kit for other graphs.')
    resource = encode_layout(doc,manifest,product_uuid)
    if len(pack)<96 or pack[:8] not in (b'SKFGPK01',b'SKFGSG01',b'SKFGUP01') or pack[16:32]!=resource[48:64] or pack[64:96]!=resource[16:48]:
        raise ValueError('Layout does not match exported native graph')
    return resource

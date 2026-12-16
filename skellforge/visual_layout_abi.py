"""Bounded, versioned Studio layout resource; no DSP or host-state changes."""
from __future__ import annotations
import re
import struct
import uuid
import zlib
from .visual_appearance import THEME_ABI, encode as encode_appearance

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
    require(isinstance(doc, dict) and type(doc.get('schema')) is int and doc['schema'] in (1,2), 'Unknown layout schema')
    styled=doc['schema']==2
    require(set(doc)==({'schema','fingerprint','width','height','components'}|({'appearance'} if styled else set())), 'Invalid layout fields')
    theme=encode_appearance(doc['appearance']) if styled else b''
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
    out = bytearray(HEADER.pack((THEME_ABI if styled else ABI).encode(), w, h, len(components), 0, bytes.fromhex(fp), uid.bytes))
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
    out += theme
    out += struct.pack('<I',zlib.crc32(out))
    return bytes(out)


GRAPH_FAMILIES = ('SKFGPK01','SKFGSG01','SKFGUP01')
SIGNAL_LAYOUT_VERSIONS = (2,3,4)
PROTECTED_METER_UUID = uuid.UUID('2d70ec50-73df-494e-bc82-a67cabf06207')


def layout_scope(kit):
    """Validate canonical capability declarations; no capability inferred from ABI alone."""
    fields=('visual_layout_abi','visual_layout_graphs','visual_layout_signal_versions','visual_layout_theme_abi')
    if 'visual_layout_theme_abi' in kit and (kit['visual_layout_theme_abi']!=THEME_ABI or kit.get('visual_layout_abi')!=ABI):raise ValueError('Unsupported native appearance capability')
    if not any(k in kit for k in fields):return ()
    graphs=kit.get('visual_layout_graphs')
    if kit.get('visual_layout_abi')!=ABI:raise ValueError('Unsupported visual layout ABI')
    if graphs==[GRAPH_FAMILIES[0]] and 'visual_layout_signal_versions' not in kit:return tuple(graphs)
    versions=kit.get('visual_layout_signal_versions')
    if (graphs==list(GRAPH_FAMILIES) and type(versions) is list and
        all(type(v) is int for v in versions) and versions==list(SIGNAL_LAYOUT_VERSIONS) and
        kit.get('abi')=='+'.join(GRAPH_FAMILIES) and type(kit.get('signal_ir_max')) is int and kit['signal_ir_max']>=4):
        return tuple(graphs)
    raise ValueError('Unsupported visual layout qualification scope')


def export_resource(doc, manifest, product_uuid, pack, kit):
    """Never send a layout to an old adapter that silently ignores it."""
    graphs=layout_scope(kit)
    if not graphs:
        raise ValueError('Installed native kit does not support designed layouts; use Layout Kit or regular VST3 export.')
    if len(pack)<100 or pack[:8] not in tuple(g.encode() for g in graphs):
        raise ValueError('Graph is outside qualified layout scope (legacy kits support generic graphs only).')
    if pack[:8]==b'SKFGSG01':
        if pack[16:32]==PROTECTED_METER_UUID.bytes:
            raise ValueError('Grasp Pro requires its original gain-reduction meter; use regular VST3 export.')
        if len(pack)<188 or pack[176:184] not in tuple(f'SKSIG00{v}'.encode() for v in SIGNAL_LAYOUT_VERSIONS):
            raise ValueError('Signal instruction version outside qualified custom layout scope; use regular VST3 export.')
    resource = encode_layout(doc,manifest,product_uuid)
    if resource[:8]==THEME_ABI.encode() and kit.get('visual_layout_theme_abi')!=THEME_ABI:
        raise ValueError('This kit has no qualified native appearance renderer. Save the styled project or explicitly reset appearance to legacy before export.')
    if len(pack)<96 or pack[:8] not in (b'SKFGPK01',b'SKFGSG01',b'SKFGUP01') or pack[16:32]!=resource[48:64] or pack[64:96]!=resource[16:48]:
        raise ValueError('Layout does not match exported native graph')
    return resource

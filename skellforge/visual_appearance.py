"""Versioned, deterministic visual appearance; no parameter or DSP mutation.

Only fixed palette/finish/font values cross the native resource boundary.
User font files, scripts and external image paths are deliberately excluded.
"""
from __future__ import annotations
import copy
import re
import struct

THEME_ABI='SKFGUI02'
THEME=struct.Struct('<12BBB2x')
FONTS=('Sans','Engraved','Mono')
FINISHES=('Glass','Ceramic','Metal')
PRESETS={
    'Crypt Glass':('#101b19','#9cddae','#eef5e9','#354740','Glass'),
    'Bone Porcelain':('#e7e3d6','#685126','#222b26','#b7bcb0','Ceramic'),
    'Grave Alloy':('#303a36','#bac6c0','#f0f0e4','#596962','Metal'),
    'Bloodstone':('#2b1518','#d99280','#f3ded3','#694044','Glass'),
    'Relic Brass':('#413a2a','#e4c987','#f2e6c5','#7a6950','Metal'),
    'Abyss':('#141b2c','#9db8e5','#edf2f9','#394963','Glass'),
}
COLORS=('background','accent','ink','surface')

def _luminance(value):
    vals=[int(value[i:i+2],16)/255 for i in (1,3,5)]
    return sum(w*(v/12.92 if v<=.04045 else ((v+.055)/1.055)**2.4) for w,v in zip((.2126,.7152,.0722),vals))

def contrast(a,b):
    lo,hi=sorted((_luminance(a),_luminance(b)));return (hi+.05)/(lo+.05)

def validate(appearance):
    if not isinstance(appearance,dict) or set(appearance)!=set(COLORS)|{'font','finish'}:raise ValueError('Invalid appearance fields')
    for key in COLORS:
        if not isinstance(appearance[key],str) or not re.fullmatch('#[0-9a-f]{6}',appearance[key]):raise ValueError('Use a #rrggbb colour for '+key)
    if appearance['font'] not in FONTS or appearance['finish'] not in FINISHES:raise ValueError('Unknown font or finish')
    if contrast(appearance['background'],appearance['ink'])<4.5:raise ValueError('Text must contrast with the faceplate (at least 4.5:1)')
    if contrast(appearance['background'],appearance['accent'])<3:raise ValueError('Accent must contrast with the faceplate (at least 3:1)')
    return copy.deepcopy(appearance)

def preset(name='Crypt Glass',font='Sans'):
    bg,accent,ink,surface,finish=PRESETS[name]
    return validate(dict(zip(COLORS,(bg,accent,ink,surface)),font=font,finish=finish))

def encode(appearance):
    a=validate(appearance)
    rgb=[int(a[k][i:i+2],16) for k in COLORS for i in (1,3,5)]
    return THEME.pack(*rgb,FONTS.index(a['font']),FINISHES.index(a['finish']))

def with_appearance(doc,appearance):
    d=copy.deepcopy(doc);d['schema']=2;d['appearance']=validate(appearance);return d

def without_appearance(doc):
    d=copy.deepcopy(doc);d['schema']=1;d.pop('appearance',None);return d

"""Offline bounded natural-language → original signal equations.

This is a deterministic intent compiler, not an LLM or an existing-engine
selector. All clauses must be recognized and all settings must fit the
actual signal-program budget. No silent fallback or ignored modifiers.
"""
from __future__ import annotations
from dataclasses import dataclass
import math
import re
from .factory_signal_plugin import SignalSession
from .factory_signal_ir import compile_signal

NUM=r'([0-9]+(?:\.[0-9]+)?|\.[0-9]+)'
EXAMPLE='Design: smooth over 12 ms then soft clip with drive 3 then blend 25% dry'
@dataclass(frozen=True)
class Design:
    source: str
    defaults: tuple
    controls: tuple
    stages: tuple
    def session(self,product=None):
        return SignalSession(self.source,product,self.defaults)

def design(prompt):
    if not isinstance(prompt,str) or not 1<=len(prompt)<=512:raise ValueError('Design prompt must be 1–512 characters')
    text=re.sub(r'\s+',' ',prompt.strip().lower())
    text=re.sub(r'^design:\s*','',text)
    text=re.sub(r'^(?:create|build|design|make)\s+(?:me\s+)?(?:an?\s+)?(?:original\s+)?(?:effect\s+(?:that|to)\s+)?','',text)
    parts=re.split(r'\s+then\s+|\s*;\s*',text)
    if not 1<=len(parts)<=4:raise ValueError('Use one to four stages separated by "then"')
    defaults=[];controls=[];states=[];stages=[];locals_=[]
    def param(label,value,low,high,unit,scale=1.):
        if not math.isfinite(value) or not low<=value<=high:raise ValueError(f'{label} must be {low:g}–{high:g} {unit}')
        if len(defaults)>=4:raise ValueError('Signal design supports at most four adjustable parameters')
        index=len(defaults);defaults.append((value-low)/(high-low));controls.append((label,low,high,unit))
        return f'({low*scale:.12g}+{(high-low)*scale:.12g}*p{index})'
    def state(expr):
        if len(states)>=4:raise ValueError('Signal design supports at most four state registers')
        index=len(states);states.append(expr(index));return states[-1]
    def local(expr):
        if len(locals_)>=16:raise ValueError('Signal design exceeds local budget')
        name='t'+str(len(locals_));locals_.append(name+' = '+expr);return name
    current='x'
    for i,part in enumerate(parts):
        if m:=re.fullmatch(r'(smooth over|lowpass at|highpass at|remove slow movement over) '+NUM+r' ms',part):
            high=m[1] in ('highpass at','remove slow movement over')
            tau=param('Time',float(m[2]),1.,100.,'ms',.001)
            c=f'exp(-dt/{tau})';x=current
            filtered=state(lambda j:f'({x}*(1-{c})+s{j}*{c})')
            current=f'({x}-{filtered})' if high else filtered
            stages.append('high-pass' if high else 'low-pass')
        elif m:=re.fullmatch(r'(lowpass|highpass|bandpass) at '+NUM+r' hz with q '+NUM,part):
            mode=m[1]
            f=param('Frequency',float(m[2]),100.,8000.,'Hz',.001)
            q=param('Resonance',float(m[3]),.5,4.,'x')
            if len(states)>2:raise ValueError('Resonant filter needs two state registers')
            i,j=len(states),len(states)+1
            g=local(f'tanpi(dt*{f}*10*10*10)')
            k=local(f'1/{q}')
            a1=local(f'1/(1+{g}*({g}+{k}))')
            a2=local(f'{g}*{a1}')
            a3=local(f'{g}*{a2}')
            x=local(current)
            v3=local(f'{x}-s{j}')
            v1=local(f'{a1}*s{i}+{a2}*{v3}')
            v2=local(f's{j}+{a2}*s{i}+{a3}*{v3}')
            states.extend((f'2*{v1}-s{i}',f'2*{v2}-s{j}'))
            current=v2 if mode=='lowpass' else v1 if mode=='bandpass' else f'({x}-{k}*{v1}-{v2})'
            stages.append('resonant '+mode)
        elif m:=re.fullmatch(r'(?:soft clip|softclip|saturate) with drive '+NUM+r'(?:x)?',part):
            gain=param('Drive',float(m[1]),1.,8.,'x')
            current=f'(tanh({current}*{gain})/tanh({gain}))';stages.append('normalized soft clip')
        elif m:=re.fullmatch(r'feedback echo after '+NUM+r' ms with '+NUM+r'% feedback and '+NUM+r'% wet',part):
            delay=param('Delay',float(m[1]),1.,250.,'ms',.001)
            feedback=param('Feedback',float(m[2]),0.,90.,'%',.01)
            wet=param('Wet mix',float(m[3]),0.,100.,'%',.01)
            if len(states)>=4:raise ValueError('Feedback echo needs a state register')
            j=len(states);x=local(current)
            # Previous-frame feedback state adds one sample to the loop.
            # Compensate that sample so the total delay equals the request.
            echo=local(f'delay_cubic(s{j},max(2*dt,{delay}-dt))')
            states.append(f'{x}+{feedback}*{echo}')
            current=f'({x}*(1-{wet})+{echo}*{wet})'
            stages.append('cubic feedback echo')
        elif m:=re.fullmatch(r'chorus at '+NUM+r' hz with depth '+NUM+r' ms and '+NUM+r'% wet',part):
            rate=param('Rate',float(m[1]),.1,5.,'Hz')
            depth=param('Depth',float(m[2]),0.,8.,'ms',.001)
            wet=param('Wet mix',float(m[3]),0.,100.,'%',.01)
            if len(states)>2:raise ValueError('Modulated delay needs two state registers')
            i,j=len(states),len(states)+1
            # Sine/cosine rotation with a cheap unit-circle correction. Store
            # cosine minus one so the zero-initialized state starts at phase 0.
            angle=local(f'6.283185307179586*{rate}*dt')
            a=local(f'sin({angle})');b=local(f'sin(1.5707963267948966+{angle})')
            u=local(f's{i}*{b}+(1+s{j})*{a}')
            v=local(f'(1+s{j})*{b}-s{i}*{a}')
            scale=local(f'1.5-.5*({u}*{u}+{v}*{v})')
            states.extend((f'{u}*{scale}',f'{v}*{scale}-1'))
            x=local(current);lag=local(f'.015+{depth}*s{i}')
            current=f'({x}*(1-{wet})+delay_cubic({x},{lag})*{wet})'
            stages.append('cubic modulated delay')
        elif m:=re.fullmatch(r'cubic delay by '+NUM+r' ms',part):
            delay=param('Delay',float(m[1]),1.,250.,'ms',.001)
            current=f'delay_cubic({current},{delay})';stages.append('cubic fractional delay')
        elif m:=re.fullmatch(r'delay by '+NUM+r' ms',part):
            delay=param('Delay',float(m[1]),1.,250.,'ms',.001)
            current=f'delay({current},{delay})';stages.append('fractional delay')
        elif m:=re.fullmatch(r'echo after '+NUM+r' ms at '+NUM+r'% wet',part):
            delay=param('Delay',float(m[1]),1.,250.,'ms',.001)
            wet=param('Wet mix',float(m[2]),0.,100.,'%',.01)
            current=f'({current}*(1-{wet})+delay({current},{delay})*{wet})';stages.append('single-tap echo')
        elif m:=re.fullmatch(r'gain '+NUM+r'(?:x)?',part):
            gain=param('Gain',float(m[1]),0.,2.,'x')
            current=f'({current}*{gain})';stages.append('gain')
        elif m:=re.fullmatch(r'level control above '+NUM+r' with response '+NUM+r' ms',part):
            threshold=param('Threshold',float(m[1]),.05,1.,'linear')
            tau=param('Response',float(m[2]),1.,100.,'ms',.001)
            c=f'exp(-dt/{tau})';x=current
            envelope=state(lambda j:f'(abs({x})*(1-{c})+s{j}*{c})')
            current=f'({x}*min(1,{threshold}/max(.00001,{envelope})))'
            stages.append('independent-channel envelope level control')
        elif m:=re.fullmatch(r'blend '+NUM+r'% dry',part):
            if i==0 or i!=len(parts)-1:raise ValueError('Dry blend must be the last stage after processing')
            mix=param('Dry mix',float(m[1]),0.,100.,'%',.01)
            current=f'({current}*(1-{mix})+x*{mix})';stages.append('parallel dry mix')
        else:
            raise ValueError('Unsupported design clause: '+part[:100]+'. Try smooth over 12 ms, highpass at 10 ms, soft clip with drive 3, gain 0.8x, level control above 0.4 with response 15 ms, delay by 80 ms, feedback echo after 100 ms with 40% feedback and 30% wet, chorus at 0.8 Hz with depth 3 ms and 25% wet, or blend 25% dry.')
    # Persist presentation hints in comments, not executable bytecode or the
    # VST3 identity. The native editor still uses stable P0…P3 labels.
    labels=tuple(controls)
    hints='; '.join(f'P{i}={label} ({lo:g}..{hi:g} {unit})' for i,(label,lo,hi,unit) in enumerate(labels))
    source='; '.join(locals_+['out = '+current]+[f's{i} = {expr}' for i,expr in enumerate(states)])+'\n# Forge request: Design: '+text+'\n# Forge design: '+hints
    compile_signal(source) # exact same limit as native capsule
    return Design(source,tuple(defaults+[0.]*(4-len(defaults))),labels,tuple(stages))

def control_hints(source):
    """Read bounded, presentation-only hints from generated source comments."""
    line=source.rpartition('\n# Forge design: ')[2]
    if not line or len(line)>256:return {}
    result={}
    for part in line.split('; '):
        m=re.fullmatch(r'P([0-3])=([A-Za-z ]{1,20}) \(([0-9.]+)\.\.([0-9.]+) (ms|x|%|linear|Hz)\)',part)
        if not m:return {}
        try:lo,hi=float(m[3]),float(m[4])
        except ValueError:return {}
        if not 0<=lo<hi<=(8000 if m[5]=='Hz' else 250):return {}
        result[int(m[1])]=(m[2],lo,hi,m[5])
    return result

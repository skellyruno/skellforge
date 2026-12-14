"""Research-only optimizer promotion gate; default to exact serial reference.

Require a complete multi-compiler matrix and a positive margin in every
timed fixture, not just the best result. Reports are supplied measurements,
not release or provenance certification.
"""
import math
def select(rows,expected,margin=1.05):
    if not math.isfinite(margin) or margin<=1:raise ValueError('Invalid speed margin')
    expected=set(expected)
    if not expected:raise ValueError('Empty fixture contract')
    seen=set();eligible=True;minimum=None
    for row in rows:
        key=(row['compiler'],row['bits'],row['channels'])
        if key not in expected or key in seen:raise ValueError('Unknown or duplicate fixture')
        seen.add(key)
        ref,alt=row['reference_ns'],row['candidate_ns']
        if any(type(x) not in (int,float) or not math.isfinite(x) or x<=0 for x in (ref,alt)):
            raise ValueError('Invalid timing')
        ratio=ref/alt
        minimum=ratio if minimum is None else min(minimum,ratio)
        eligible=eligible and row.get('exact') is True and ratio>=margin
    if seen!=expected:raise ValueError('Incomplete matrix')
    return {'selected':'candidate' if eligible else 'reference','minimum_speedup':minimum,
            'required_margin':margin,'release_qualified':False}

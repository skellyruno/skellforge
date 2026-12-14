"""Bounded, reproducible compressor LUT architecture search.

The selection is a research recommendation only. Timing is reported, but
selection uses a deterministic memory-first objective and strict error gates.
No production engine, plugin identity or default implementation is modified.
"""
from __future__ import annotations
import hashlib
import math
from .factory_lab import generate as lab_generate

WIDTHS=(3,4,5,6,7,8)
DETECTORS=('peak','rms')
REFERENCE='static constexpr int mantissaBits=6, shift=52-mantissaBits;'

def generate(detector,bits,settings=None):
    if detector not in DETECTORS or type(bits) is not int or bits not in WIDTHS:
        raise ValueError('Unknown detector or table width')
    source,manifest=lab_generate('compressor',detector+'-lut',settings)
    if source.count(REFERENCE)!=1:
        raise ValueError('Reviewed table lowering changed')
    source=source.replace(REFERENCE,REFERENCE.replace('Bits=6','Bits='+str(bits)))
    manifest.update(mantissa_bits=bits,table_bytes=((43<<bits)+1)*8,
                    source_sha256=hashlib.sha256(source.encode()).hexdigest(),
                    origin='forge-lut-search',release_qualified=False)
    return source,manifest

def choose(rows,fixture_ids,error_limit):
    """Require complete, identical fixture coverage for every width.

    Rows are measured candidates, not predictions. Select the smallest
    qualifying table; validation on separate held-out fixtures follows.
    """
    expected=set(fixture_ids)
    if not expected or not math.isfinite(error_limit) or error_limit<=0:
        raise ValueError('Invalid qualification contract')
    if len(rows)!=len(WIDTHS) or {r['bits'] for r in rows}!=set(WIDTHS):
        raise ValueError('Incomplete width search')
    qualified=[]
    for row in rows:
        metrics=row['errors']
        if set(metrics)!=expected or not all(type(v) in (int,float) and math.isfinite(v) and v>=0 for v in metrics.values()):
            raise ValueError('Incomplete or invalid measurements')
        if max(metrics.values())<=error_limit:qualified.append(row['bits'])
    return min(qualified) if qualified else None

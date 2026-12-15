"""Stable DEV identities and parameter contracts; not a catalog reservation or host adapter."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import pathlib
import uuid
import unittest
from dataclasses import asdict, dataclass

from .factory_v2 import Node, graph, token
from .factory_dsp import LIMITS
from .factory_prompt import parse

UNITS = {'gain': 'dB', 'lowpass': 'Hz', 'saturate': 'x'}


def canonical_uuid(value):
    parsed = uuid.UUID(str(value))
    if parsed.int == 0:
        raise ValueError('Nil product identity is forbidden')
    return str(parsed)


def class_ids(product, variant):
    namespace = uuid.UUID(canonical_uuid(product))
    token(variant)
    return tuple(uuid.uuid5(namespace, f'skellforge-vst3:{variant}:{role}').hex.upper()
                 for role in ('processor', 'controller'))


def parameter_id(product, key):
    digest = hashlib.sha256(f'skellforge-param-v1:{canonical_uuid(product)}:{key}'.encode()).digest()
    return int.from_bytes(digest[:4], 'big') & 0x7fffffff


@dataclass(frozen=True)
class Parameter:
    key: str
    id: int
    kind: str
    minimum: float
    maximum: float
    default: float
    unit: str

    def normalize(self, value):
        if type(value) not in (int, float) or not self.minimum <= value <= self.maximum:
            raise ValueError('Physical value outside contract')
        if self.kind == 'lowpass':
            return math.log(value / self.minimum) / math.log(self.maximum / self.minimum)
        return (value - self.minimum) / (self.maximum - self.minimum)

    def physical(self, value):
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise ValueError('Normalized value outside contract')
        if value == 0:
            return self.minimum
        if value == 1:
            return self.maximum
        if self.kind == 'lowpass':
            return self.minimum * (self.maximum / self.minimum) ** value
        return self.minimum + (self.maximum - self.minimum) * value


def descriptors(product, nodes, edges, values, previous=(), retired=()):
    """Stable explicit node IDs; caller must preserve semantic node identity on edits.

    Removed parameter keys/IDs are tombstoned. No auto-reconciliation of ordinal
    prompt node IDs on revision, no hidden remapping or catalog reservation.
    """
    product = canonical_uuid(product)
    ir = graph(nodes, edges)
    previous, retired = tuple(previous), tuple(retired)
    old = {p.key: p for p in previous}
    tomb = dict(retired)
    used = set(tomb.values())
    if (len(old) != len(previous) or len(tomb) != len(retired) or len(used) != len(tomb)
            or set(old) & set(tomb)):
        raise ValueError('Duplicate or reused historical parameter identity')
    for key, number in tomb.items():
        token(key)
        if type(number) is not int or number == 0 or number != parameter_id(product, key):
            raise ValueError('Invalid retired parameter identity')
    for p in previous:
        token(p.key)
        if (p.kind not in LIMITS or p.id != parameter_id(product, p.key) or not p.id or p.id in used
                or (p.minimum, p.maximum) != LIMITS[p.kind] or p.unit != UNITS[p.kind]):
            raise ValueError('Invalid historical parameter contract')
        p.normalize(p.default)
        used.add(p.id)
    expected = {n['id'] for n in ir['nodes'] if n['kind'] in LIMITS}
    if set(values) != expected:
        raise ValueError('Missing or extra parameter value')
    result = []
    for n in ir['nodes']:
        key, kind = n['id'], n['kind']
        if kind in ('input', 'output', 'mix'):
            continue
        if kind not in LIMITS:
            raise ValueError('Unsupported parameterized component')
        lo, hi = LIMITS[kind]
        default = values[key]
        number = parameter_id(product, key)
        if not number or key in tomb:
            raise ValueError('Retired or reserved identity')
        p = Parameter(key, number, kind, lo, hi, default, UNITS[kind])
        p.normalize(default)
        if key in old:
            if p != old[key]:
                raise ValueError('Existing parameter contract changed; explicit migration required')
        elif number in used:
            raise ValueError('Parameter ID collision; choose a new explicit node ID')
        used.add(number)
        result.append(p)
    for key in old.keys() - expected:
        tomb[key] = old[key].id
    return tuple(result), tuple(sorted(tomb.items()))


def initial_manifest(prompt, product, variant='native-dev'):
    """Initial creation only; do not use positional prompt IDs to revise a project."""
    product = canonical_uuid(product)
    nodes, edges, values = parse(prompt)
    params, retired = descriptors(product, nodes, edges, values)
    processor, controller = class_ids(product, variant)
    return {'schema': 1, 'status': 'unreserved_dev_manifest', 'product_uuid': product,
            'variant': variant, 'processor_fuid': processor, 'controller_fuid': controller,
            'graph': graph(nodes, edges), 'parameters': [asdict(p) for p in params],
            'retired': list(retired), 'host_automation_verified': False}


class Tests(unittest.TestCase):
    product = 'fca5187c-4222-4a45-a9d4-0fb843713b87'
    prompt = 'Create a stereo effect: gain -6 dB, lowpass 3.5 kHz, saturation 1.7.'

    def test_manifest(self):
        a = initial_manifest(self.prompt, self.product)
        self.assertEqual(a, initial_manifest(self.prompt, self.product))
        b = initial_manifest(self.prompt, self.product, 'juce-dev')
        self.assertNotEqual(a['processor_fuid'], b['processor_fuid'])
        self.assertEqual(a['parameters'], b['parameters'])
        self.assertNotEqual(a['processor_fuid'], a['controller_fuid'])
        self.assertFalse(a['host_automation_verified'])
        self.assertNotEqual(a['processor_fuid'], initial_manifest(self.prompt, str(uuid.uuid4()))['processor_fuid'])

    def test_mappings(self):
        n,e,v = parse(self.prompt)
        params,_ = descriptors(self.product,n,e,v)
        for p in params:
            self.assertAlmostEqual(p.physical(p.normalize(p.default)), p.default)
            for i in range(1001):
                self.assertAlmostEqual(p.normalize(p.physical(i/1000)),i/1000,places=12)
            for bad in (float('nan'),float('inf'),-1,2,True):
                with self.assertRaises(ValueError):
                    p.physical(bad)

    def test_revision(self):
        n,e,v = parse(self.prompt)
        p,_ = descriptors(self.product,n,e,v)
        self.assertEqual(descriptors(self.product,reversed(n),reversed(e),v,p),(p,()))
        reduced=[n[0],n[1],n[2],n[-1]]
        edges=[('input','fx0'),('fx0','fx1'),('fx1','output')]
        active,tomb=descriptors(self.product,reduced,edges,{'fx0':-6.,'fx1':3500.},p)
        self.assertEqual(tomb,(('fx2',p[2].id),))
        with self.assertRaises(ValueError):
            descriptors(self.product,n,e,v,active,tomb)
        with self.assertRaises(ValueError):
            descriptors(self.product,n,e,{**v,'fx0':-3.},p)
        from dataclasses import replace
        with self.assertRaises(ValueError):
            descriptors(self.product,n,e,v,(replace(p[0],id=p[0].id+1),*p[1:]))

    def test_unsupported(self):
        for prompt in ('Build Skelliere', 'Build mono effect: gain 0 dB, delay 10 ms'):
            with self.assertRaises(ValueError):
                initial_manifest(prompt,self.product)
        with self.assertRaises(ValueError):
            initial_manifest(self.prompt,'00000000-0000-0000-0000-000000000000')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--self-test',action='store_true')
    p.add_argument('--prompt')
    p.add_argument('--product-uuid',help='Persist this exact UUID for the product; omit for new DEV identity')
    p.add_argument('--variant',default='native-dev')
    p.add_argument('--out',type=pathlib.Path)
    a = p.parse_args()
    if a.self_test:
        return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if a.prompt is None or a.out is None:
        p.error('Provide --prompt and --out')
    try:
        manifest=initial_manifest(a.prompt,a.product_uuid or str(uuid.uuid4()),a.variant)
        with a.out.open('x',encoding='utf-8') as f:
            json.dump(manifest,f,indent=2,allow_nan=False)
            f.write('\n')
    except (ValueError,OSError) as exc:
        p.error(str(exc))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

"""Factory v2: declarative target registry, audio graph and battle planning.

Descriptors are data, not executable adapters. Plans and supplied measurements
are not build, audio, host or release evidence. No commands are executed here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import unittest
from dataclasses import asdict, dataclass
from itertools import product


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def token(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', value):
        raise ValueError('Invalid identifier')
    return value


@dataclass(frozen=True)
class Target:
    language: str
    backend: str
    capabilities: tuple[str, ...] = ()

    def __post_init__(self):
        token(self.language)
        token(self.backend)
        if not isinstance(self.capabilities, tuple) or len(set(self.capabilities)) != len(self.capabilities):
            raise ValueError('Capabilities must be a unique tuple')
        for cap in self.capabilities:
            token(cap)

    @property
    def key(self):
        return self.language + '/' + self.backend


class Registry:
    def __init__(self):
        self._targets = {}

    def register(self, target):
        if not isinstance(target, Target) or target.key in self._targets:
            raise ValueError('Invalid or duplicate target')
        self._targets[target.key] = target

    def targets(self):
        return tuple(self._targets[k] for k in sorted(self._targets))


def default_registry():
    registry = Registry()
    for language, backend in product(('cpp', 'skelllang'), ('juce', 'skellnative')):
        registry.register(Target(language, backend))
    return registry


@dataclass(frozen=True)
class Node:
    id: str
    kind: str
    channels: int = 2

    def __post_init__(self):
        token(self.id)
        token(self.kind)
        if type(self.channels) is not int or self.channels not in (1, 2):
            raise ValueError('Only mono/stereo audio is supported in graph v1')


def graph(nodes, edges):
    """Validate a bounded audio DAG with explicit fan-in and channel contracts."""
    nodes, edges = tuple(nodes), tuple(edges)
    if not 2 <= len(nodes) <= 256 or len(edges) > 2048:
        raise ValueError('Graph size out of bounds')
    by_id = {n.id: n for n in nodes}
    if len(by_id) != len(nodes) or not {'input', 'output'} <= set(by_id):
        raise ValueError('Unique nodes and input/output are required')
    if by_id['input'].kind != 'input' or by_id['output'].kind != 'output':
        raise ValueError('Invalid endpoint kinds')
    if any(n.kind in ('input', 'output') and n.id != n.kind for n in nodes):
        raise ValueError('Unexpected endpoint')
    incoming = {k: [] for k in by_id}
    outgoing = {k: [] for k in by_id}
    seen = set()
    for a, b in edges:
        if a not in by_id or b not in by_id or a == b or (a, b) in seen or a == 'output' or b == 'input':
            raise ValueError('Invalid edge')
        if by_id[a].channels != by_id[b].channels:
            raise ValueError('Channel mismatch')
        seen.add((a, b))
        outgoing[a].append(b)
        incoming[b].append(a)
    for k, n in by_id.items():
        if (k != 'input' and not incoming[k]) or (k != 'output' and not outgoing[k]):
            raise ValueError('Disconnected node')
        if len(incoming[k]) > 1 and n.kind != 'mix':
            raise ValueError('Fan-in requires explicit mix')
        if n.kind == 'mix' and len(incoming[k]) < 2:
            raise ValueError('Mix requires at least two inputs')
    pending = {k: len(v) for k, v in incoming.items()}
    ready, order = ['input'], []
    while ready:
        k = ready.pop(0)
        order.append(k)
        for dest in sorted(outgoing[k]):
            pending[dest] -= 1
            if pending[dest] == 0:
                ready.append(dest)
        ready.sort()
    if len(order) != len(nodes):
        raise ValueError('Cycle or unreachable node')
    return {'schema': 1, 'nodes': [asdict(by_id[k]) for k in sorted(by_id)],
            'edges': sorted([a, b] for a, b in seen), 'order': order}


def battle(request, registry):
    """Create same-requirements candidates. Declarations never qualify a target."""
    required = set(request['required_capabilities'])
    gates = list(request['required_gates'])
    shared = {k: request[k] for k in ('prompt', 'benchmark', 'mode')}
    shared.update(required_capabilities=sorted(required), required_gates=sorted(gates))
    fingerprint = digest(shared)
    return {'schema': 2, 'request_sha256': fingerprint, 'requirements': shared,
            'status': 'planning_only', 'candidates': [
                {'target': t.key, 'declared_missing': sorted(required - set(t.capabilities)),
                 'status': 'unverified', 'execution_enabled': False}
                for t in registry.targets()]}


METRICS = ('cpu_p99_ms', 'latency_samples', 'memory_bytes', 'build_seconds', 'audio_error')


def compare(campaign, reports, context_sha256):
    """Compare supplied reports only; no authenticity, release or winner claim.

    Context must fingerprint identical fixtures, hardware, rate, block, graph,
    measurement procedure and run policy. Metrics are nonnegative and minimized.
    """
    if not re.fullmatch(r'[0-9a-f]{64}', context_sha256):
        raise ValueError('Invalid context fingerprint')
    expected = {c['target'] for c in campaign['candidates']}
    gates = set(campaign['requirements']['required_gates'])
    usable, excluded, seen = {}, {}, set()
    for r in reports:
        key = r['target']
        if key not in expected or key in seen:
            raise ValueError('Unknown or duplicate report')
        seen.add(key)
        if (r.get('context_sha256') != context_sha256 or
                r.get('request_sha256') != campaign['request_sha256'] or
                not re.fullmatch(r'[0-9a-f]{64}', r.get('artifact_sha256', ''))):
            excluded[key] = 'incompatible_or_missing_provenance'
            continue
        if set(r.get('gates', {})) != gates or any(v != 'pass' for v in r['gates'].values()):
            excluded[key] = 'gates_not_passed'
            continue
        m = r.get('metrics', {})
        if set(m) != set(METRICS) or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in m.values()):
            excluded[key] = 'invalid_metrics'
            continue
        usable[key] = m
    for key in expected - seen:
        excluded[key] = 'missing_report'
    frontier = [a for a, x in sorted(usable.items()) if not any(
        all(y[k] <= x[k] for k in METRICS) and any(y[k] < x[k] for k in METRICS)
        for b, y in usable.items() if b != a)]
    return {'status': 'supplied_reports_only', 'complete': not excluded,
            'comparable': sorted(usable), 'excluded': dict(sorted(excluded.items())),
            'pareto_frontier': frontier, 'release_qualified': False}


class Tests(unittest.TestCase):
    def setUp(self):
        self.req = {'prompt': 'Build rack', 'benchmark': 'skelliere', 'mode': 'professional',
                    'required_capabilities': ['eq', 'delay'], 'required_gates': ['dsp', 'host']}
        self.reg = default_registry()

    def test_registry(self):
        self.assertEqual(len(self.reg.targets()), 4)
        self.reg.register(Target('rust', 'nih-plug', ('eq',)))
        with self.assertRaises(ValueError):
            self.reg.register(Target('rust', 'nih-plug'))
        c = battle(self.req, self.reg)
        self.assertEqual(len(c['candidates']), 5)
        self.assertTrue(all(not x['execution_enabled'] for x in c['candidates']))
        self.assertEqual(c['candidates'][2]['declared_missing'], ['delay'])

    def test_graph(self):
        ns = [Node('input', 'input'), Node('a', 'eq'), Node('b', 'delay'), Node('sum', 'mix'), Node('output', 'output')]
        es = [('input', 'a'), ('input', 'b'), ('a', 'sum'), ('b', 'sum'), ('sum', 'output')]
        self.assertEqual(graph(ns, es), graph(reversed(ns), reversed(es)))
        for bad in (es + [('sum', 'a')], es + [es[0]], es[:-1], es + [('a', 'output')]):
            with self.assertRaises(ValueError):
                graph(ns, bad)
        with self.assertRaises(ValueError):
            graph([Node('input', 'input', 1), Node('output', 'output')], [('input', 'output')])

    def test_cycle(self):
        ns = [Node('input', 'input'), Node('output', 'output'), Node('a', 'eq'), Node('b', 'delay')]
        with self.assertRaises(ValueError):
            graph(ns, [('input', 'output'), ('a', 'b'), ('b', 'a')])

    def test_battle(self):
        c = battle(self.req, self.reg)
        self.assertEqual(c, battle(self.req, self.reg))
        ctx = 'a' * 64
        reports = [{'target': x['target'], 'request_sha256': c['request_sha256'],
                    'context_sha256': ctx, 'artifact_sha256': digest(x['target']),
                    'gates': {'dsp': 'pass', 'host': 'pass'},
                    'metrics': dict.fromkeys(METRICS, i + 1)} for i, x in enumerate(c['candidates'])]
        self.assertEqual(compare(c, reports, ctx)['pareto_frontier'], [reports[0]['target']])
        reports[0]['gates']['host'] = 'fail'
        reports[1]['metrics']['audio_error'] = float('nan')
        reports[2]['context_sha256'] = 'b' * 64
        result = compare(c, reports, ctx)
        self.assertEqual(len(result['excluded']), 3)
        self.assertFalse(result['complete'])
        self.assertFalse(result['release_qualified'])
        with self.assertRaises(ValueError):
            compare(c, reports + reports[:1], ctx)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--benchmark', choices=('skelliere', 'pitch-corrector'))
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not args.benchmark:
        parser.error('Specify a benchmark or --self-test')
    from .factory import plan
    print(json.dumps(battle(asdict(plan(benchmark=args.benchmark)), default_registry()), indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

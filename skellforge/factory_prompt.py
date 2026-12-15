"""Restricted text-to-DSP entry point; not general AI prompt interpretation."""
from __future__ import annotations

import argparse
import pathlib
import re
import unittest

from .factory_dsp import lower
from .factory_v2 import Node

NUMBER = r'[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)'
PATTERNS = {
    'gain': re.compile(rf'gain\s+({NUMBER})\s*db', re.I),
    'lowpass': re.compile(rf'low[ -]?pass\s+({NUMBER})\s*(hz|khz)', re.I),
    'saturate': re.compile(rf'saturat(?:ion|e)\s+({NUMBER})(?:\s*x)?', re.I),
}


def parse(prompt):
    """Parse whole request or fail. Never silently omit unsupported requirements."""
    if not isinstance(prompt, str) or len(prompt) > 4096:
        raise ValueError('Invalid prompt')
    match = re.fullmatch(r'(?:create|build|make)\s+(?:a\s+)?(mono|stereo)\s+effect\s*:\s*(.+)', prompt.strip(), re.I)
    if not match:
        raise ValueError('Expected: Create a stereo effect: gain -6 dB, lowpass 3.5 kHz, saturation 1.7')
    channels = 1 if match[1].lower() == 'mono' else 2
    parts = match[2].rstrip('.').split(',')
    if not 1 <= len(parts) <= 32:
        raise ValueError('Expected 1–32 components')
    nodes = [Node('input', 'input', channels)]
    edges, values = [], {}
    for i, part in enumerate(parts):
        for kind, pattern in PATTERNS.items():
            m = pattern.fullmatch(part.strip())
            if m:
                value = float(m[1])
                if kind == 'lowpass' and m[2].lower() == 'khz':
                    value *= 1000
                key = f'fx{i}'
                edges.append((nodes[-1].id, key))
                nodes.append(Node(key, kind, channels))
                values[key] = value
                break
        else:
            raise ValueError('Unsupported component or extra requirements: ' + part.strip())
    edges.append((nodes[-1].id, 'output'))
    nodes.append(Node('output', 'output', channels))
    return nodes, edges, values


def generate(prompt):
    return lower(*parse(prompt))


class Tests(unittest.TestCase):
    def test_parse(self):
        n, e, v = parse('Create a stereo effect: gain -6 dB, low pass 3.5 kHz, saturation 1.7.')
        self.assertEqual(v, {'fx0': -6., 'fx1': 3500., 'fx2': 1.7})
        self.assertEqual(e, [('input','fx0'),('fx0','fx1'),('fx1','fx2'),('fx2','output')])
        self.assertTrue(all(x.channels == 2 for x in n))
        self.assertEqual(n[2].kind, 'lowpass')
        self.assertIn('forge_process', generate('Build mono effect: gain 0 db'))

    def test_fail_closed(self):
        for p in ('Build Skelliere', 'Create a stereo effect: gain 0 dB, reverb',
                  'Create a stereo effect: gain 0 dB with automation',
                  'Create a stereo effect: gain 100 dB', 'Make a mono effect: lowpass nan hz'):
            with self.subTest(p=p), self.assertRaises(ValueError):
                generate(p)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prompt')
    p.add_argument('--out', type=pathlib.Path)
    p.add_argument('--self-test', action='store_true')
    args = p.parse_args()
    if args.self_test:
        return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if args.prompt is None or args.out is None:
        p.error('Provide --prompt and --out')
    try:
        source = generate(args.prompt)
        with args.out.open('x', encoding='utf-8') as f:
            f.write(source)
    except (ValueError, OSError) as exc:
        p.error(str(exc))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

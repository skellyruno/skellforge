"""Emit C++ control descriptors from the same validated Forge creation request."""
from __future__ import annotations

import argparse
import pathlib

from .factory_identity import descriptors
from .factory_prompt import parse

TITLES = {'gain': 'Gain', 'lowpass': 'Lowpass', 'saturate': 'Saturation'}


def generate(prompt, product):
    params, _ = descriptors(product, *parse(prompt))
    return render(params)


def render(params, *, named=False):
    rows = []
    for p in params:
        title = p.key.replace('-', ' ').replace('_', ' ').title() if named else TITLES[p.kind]
        rows.append(f'    {{{p.id}u, "{p.key}", "{title}", "{p.unit}", '
                    f'{float(p.minimum)!r}, {float(p.maximum)!r}, {float(p.default)!r}, '
                    f'{p.normalize(p.default)!r}, {str(p.kind == "lowpass").lower()}}},')
    return '\n'.join([
        '#pragma once', '#include <cstdint>', '#include <cstddef>',
        'namespace forge_generated {',
        'struct Control { std::uint32_t id; const char* key; const char* title; const char* unit;',
        'double low, high, initial, normalizedDefault; bool logarithmic; };',
        'inline constexpr Control controls[] = {', *rows, '};',
        'inline constexpr std::size_t controlCount=sizeof(controls)/sizeof(controls[0]);',
        '} // namespace forge_generated', ''])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--prompt',required=True)
    p.add_argument('--product-uuid',required=True)
    p.add_argument('--out',type=pathlib.Path,required=True)
    a=p.parse_args()
    with a.out.open('x',encoding='utf-8',newline='\n') as f:
        f.write(generate(a.prompt,a.product_uuid))
    return 0


if __name__=='__main__':
    raise SystemExit(main())

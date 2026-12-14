"""Bounded factory graph to portable C++17 DSP, not a plugin wrapper."""
from __future__ import annotations

import argparse
import ctypes
import math
import pathlib
import shutil
import subprocess
import tempfile
import unittest

from .factory_v2 import Node, graph

# Units and limits are part of the v1 component contract. Values are fixed
# at generation time; host automation, state and wrapper integration are future work.
LIMITS = {'gain': (-60., 24.), 'lowpass': (20., 20000.), 'saturate': (0.1, 8.)}


def lower(nodes, edges, values):
    ir = graph(nodes, edges)
    by_id = {n['id']: n for n in ir['nodes']}
    expected = {k for k, n in by_id.items() if n['kind'] in LIMITS}
    if set(values) != expected:
        raise ValueError('Supply exactly one value per parameterized node')
    for k, n in by_id.items():
        kind = n['kind']
        if kind not in (*LIMITS, 'input', 'output', 'mix'):
            raise ValueError('Unsupported component: ' + kind)
        if k in expected:
            v = values[k]
            lo, hi = LIMITS[kind]
            if type(v) not in (float, int) or not lo <= v <= hi:
                raise ValueError('Parameter outside component contract')
    incoming = {k: [] for k in by_id}
    for a, b in ir['edges']:
        incoming[b].append(a)
    channels = by_id['input']['channels']
    states, setup, process = [], [], []
    for k in ir['order']:
        kind = by_id[k]['kind']
        if kind == 'input':
            process.append('double v_input = clean(sample);')
            continue
        sources = ['v_' + x for x in incoming[k]]
        src = sources[0]
        if kind == 'gain':
            states.append(f'double p_{k};')
            setup.append(f'p_{k} = std::pow(10.0, {float(values[k])!r}/20.0);')
            expr = f'{src} * s.p_{k}'
        elif kind == 'saturate':
            states.extend([f'double p_{k};', f'double norm_{k};'])
            setup.append(f'p_{k} = {float(values[k])!r};')
            setup.append(f'norm_{k} = std::tanh(p_{k});')
            expr = f'std::tanh({src} * s.p_{k}) / s.norm_{k}'
        elif kind == 'lowpass':
            states.extend([f'double p_{k};', f'double z_{k}[{channels}] = {{}};'])
            setup.append(f'p_{k} = -std::expm1(-6.283185307179586 * std::min({float(values[k])!r}, rate * 0.49) / rate);')
            process.append(f's.z_{k}[c] = clean(s.z_{k}[c] + s.p_{k} * ({src} - s.z_{k}[c]));')
            expr = f's.z_{k}[c]'
        elif kind == 'mix':
            expr = '(' + ' + '.join(sources) + f') / {len(sources)}.0'
        else:
            expr = src
        # Output and the lowpass state already passed the identical clean gate.
        if kind in ('lowpass', 'output'):
            process.append(f'double v_{k} = {expr};')
        else:
            process.append(f'double v_{k} = clean({expr});')
    return '\n'.join([
        '#include <algorithm>', '#include <cmath>', '#include <cstddef>', '#include <new>', '#include <limits>',
        'static double clean(double x) noexcept { return std::isfinite(x) && std::abs(x) >= 1e-30 ? x : 0.0; }',
        'struct State {', *states, 'explicit State(double rate) noexcept {',
        '(void)rate;', *setup, '}', '};',
        'extern "C" void* forge_create(double rate) noexcept {',
        'if (!std::isfinite(rate) || rate < 1000 || rate > 2000000) return nullptr;',
        'return new (std::nothrow) State(rate);', '}',
        'extern "C" void forge_destroy(void* ptr) noexcept { delete static_cast<State*>(ptr); }',
        'static inline double tick(State& s, unsigned c, double sample) noexcept {',
        '(void)s; (void)c;', *process, 'return v_output;', '}',
        'extern "C" void forge_process(void* ptr, const double* input, double* output, std::size_t frames) noexcept {',
        'if (!ptr || !input || !output) return;', 'auto& s = *static_cast<State*>(ptr);',
        f'if (frames > static_cast<std::size_t>(-1) / {channels}) return;',
        f'for (std::size_t f=0; f<frames; ++f) for (unsigned c=0; c<{channels}; ++c) {{',
        f'const auto i=f*{channels}+c;', 'output[i]=tick(s,c,input[i]);', '}', '}',
        '// Planar ABI: corresponding channels may alias; other overlaps are unsupported.',
        '// Zero frames are a no-op. All pointers are validated before any writes.',
        'template<class T> static int planar(void* ptr, const T* const* in, T* const* out, unsigned count, std::size_t frames) noexcept {',
        f'if (!ptr || count != {channels}) return 0;', 'if (!frames) return 1;',
        'if (!in || !out || frames > static_cast<std::size_t>(-1) / sizeof(T)) return 0;',
        'for (unsigned c=0; c<count; ++c) if (!in[c] || !out[c]) return 0;',
        'auto& s = *static_cast<State*>(ptr);',
        'for (unsigned c=0; c<count; ++c) for (std::size_t f=0; f<frames; ++f) {',
        'const double value=tick(s,c,static_cast<double>(in[c][f]));',
        'if (sizeof(T)==sizeof(float) && std::abs(value) > static_cast<double>(std::numeric_limits<T>::max())) out[c][f]=T(0);',
        'else out[c][f]=static_cast<T>(value);', '}', 'return 1;', '}',
        'extern "C" int forge_process_planar64(void* p, const double* const* i, double* const* o, unsigned n, std::size_t f) noexcept { return planar(p,i,o,n,f); }',
        'extern "C" int forge_process_planar32(void* p, const float* const* i, float* const* o, unsigned n, std::size_t f) noexcept { return planar(p,i,o,n,f); }',
        ''])


def example():
    nodes = [Node('input', 'input'), Node('trim', 'gain'), Node('tone', 'lowpass'),
             Node('color', 'saturate'), Node('blend', 'mix'), Node('output', 'output')]
    edges = [('input', 'trim'), ('trim', 'tone'), ('trim', 'color'),
             ('tone', 'blend'), ('color', 'blend'), ('blend', 'output')]
    return nodes, edges, {'trim': -6., 'tone': 3500., 'color': 1.7}


class Tests(unittest.TestCase):
    def test_contract(self):
        n, e, v = example()
        self.assertEqual(lower(n, e, v), lower(reversed(n), reversed(e), v))
        for bad in ({}, {**v, 'trim': float('nan')}, {**v, 'tone': 99999}, {**v, 'color': True}):
            with self.assertRaises(ValueError):
                lower(n, e, bad)
        with self.assertRaises(ValueError):
            lower([Node('input','input'), Node('x','delay'), Node('output','output')], [('input','x'),('x','output')], {})

    def test_fixed_parameter_hoisting(self):
        source = lower(*example())
        self.assertIn('norm_color = std::tanh(p_color);', source)
        self.assertIn('std::tanh(v_trim * s.p_color) / s.norm_color', source)
        self.assertNotIn('std::tanh(s.p_color)', source)
        self.assertIn('double v_output = v_blend;', source)
        self.assertIn('double v_tone = s.z_tone[c];', source)

    def test_planar_audio(self):
        compilers = [x for x in ('g++', 'clang++') if shutil.which(x)]
        if not compilers:
            self.skipTest('No C++ compiler')
        with tempfile.TemporaryDirectory() as tmp:
            for channels in (1, 2):
                nodes, edges, values = example()
                nodes = [Node(n.id, n.kind, channels) for n in nodes]
                src = pathlib.Path(tmp) / 'dsp.cpp'
                src.write_text(lower(nodes, edges, values), encoding='utf-8')
                for compiler in compilers:
                    lib = pathlib.Path(tmp) / f'{compiler}-{channels}.so'
                    subprocess.run([compiler, '-std=c++17', '-O2', '-Wall', '-Wextra', '-Werror', '-shared', '-fPIC', str(src), '-o', str(lib)], check=True)
                    dll = ctypes.CDLL(str(lib))
                    dll.forge_create.argtypes = [ctypes.c_double]
                    dll.forge_create.restype = ctypes.c_void_p
                    dll.forge_destroy.argtypes = [ctypes.c_void_p]
                    dll.forge_destroy.restype = None
                    dll.forge_process.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.c_size_t]
                    dll.forge_process.restype = None
                    for typ, bits in ((ctypes.c_float, 32), (ctypes.c_double, 64)):
                        fn = getattr(dll, f'forge_process_planar{bits}')
                        ptr = ctypes.POINTER(typ)
                        fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(ptr), ctypes.POINTER(ptr), ctypes.c_uint, ctypes.c_size_t]
                        fn.restype = ctypes.c_int
                        for rate in (44100, 48000, 96000, 192000):
                            for block in (1, 17, 256, 1024):
                                with self.subTest(channels=channels, compiler=compiler, bits=bits, rate=rate, block=block):
                                    handles = [dll.forge_create(rate) for _ in range(2)]
                                    self.assertTrue(all(handles))
                                    try:
                                        self.assertEqual(fn(handles[0], None, None, channels, 0), 1)
                                        self.assertEqual(fn(handles[0], None, None, channels+1, 0), 0)
                                        for pass_index in range(3):
                                            planes = [(typ*block)(*[math.sin((pass_index*block+i)*.071+c)*.7 if i%13 else float('nan') for i in range(block)]) for c in range(channels)]
                                            inter = (ctypes.c_double*(channels*block))(*[planes[c][i] for i in range(block) for c in range(channels)])
                                            pointers = (ptr*channels)(*[ctypes.cast(x,ptr) for x in planes])
                                            output = [(typ*block)(*([42.]*block)) for _ in range(channels)]
                                            outptr = (ptr*channels)(*[ctypes.cast(x,ptr) for x in output])
                                            bad = (ptr*channels)(*pointers)
                                            bad[channels-1] = ptr()
                                            self.assertEqual(fn(handles[0], bad, outptr, channels, block), 0)
                                            self.assertTrue(all(x == 42. for plane in output for x in plane))
                                            dest = pointers if pass_index%2 else outptr
                                            self.assertEqual(fn(handles[0], pointers, dest, channels, block), 1)
                                            dll.forge_process(handles[1], inter, inter, block)
                                            for c in range(channels):
                                                self.assertEqual(list(dest[c][:block]), [typ(inter[i*channels+c]).value for i in range(block)])
                                    finally:
                                        for handle in handles:
                                            dll.forge_destroy(handle)

    def test_compiled_audio(self):
        compilers = [x for x in ('g++', 'clang++') if shutil.which(x)]
        if not compilers:
            self.skipTest('No C++ compiler')
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp) / 'dsp.cpp'
            src.write_text(lower(*example()), encoding='utf-8')
            for compiler in compilers:
                with self.subTest(compiler=compiler):
                    lib = pathlib.Path(tmp) / (compiler + '.so')
                    subprocess.run([compiler, '-std=c++17','-O2','-Wall','-Wextra','-Werror','-shared','-fPIC',str(src),'-o',str(lib)], check=True)
                    dll = ctypes.CDLL(str(lib))
                    dll.forge_create.argtypes = [ctypes.c_double]
                    dll.forge_create.restype = ctypes.c_void_p
                    dll.forge_destroy.argtypes = [ctypes.c_void_p]
                    ptr = ctypes.POINTER(ctypes.c_double)
                    dll.forge_process.argtypes = [ctypes.c_void_p,ptr,ptr,ctypes.c_size_t]
                    dll.forge_process.restype = dll.forge_destroy.restype = None
                    self.assertFalse(dll.forge_create(float('nan')))
                    for rate in (44100,48000,96000,192000):
                        data = [0.7*math.sin(i*.071) if i%2 == 0 else 0.0 for i in range(2048)]
                        data[16] = float('nan')
                        gain = 10**(-6/20)
                        coef = -math.expm1(-2*math.pi*3500/rate)
                        state = [0.,0.]
                        expected = []
                        for i, x in enumerate(data):
                            x = (x if math.isfinite(x) else 0.)*gain
                            c = i%2
                            state[c] += coef*(x-state[c])
                            expected.append((state[c]+math.tanh(x*1.7)/math.tanh(1.7))/2)
                        for block in (1,17,256,1024):
                            handle = dll.forge_create(rate)
                            self.assertTrue(handle)
                            actual = []
                            try:
                                for start in range(0,len(data),2*block):
                                    part = data[start:start+2*block]
                                    buf = (ctypes.c_double*len(part))(*part)
                                    dll.forge_process(handle,buf,buf,len(part)//2)
                                    actual.extend(buf)
                            finally:
                                dll.forge_destroy(handle)
                            self.assertTrue(all(math.isfinite(x) for x in actual))
                            self.assertLess(max(abs(a-b) for a,b in zip(actual,expected)), 1e-12)
                            self.assertTrue(all(x == 0 for x in actual[1::2]))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--self-test', action='store_true')
    p.add_argument('--emit-example', type=pathlib.Path)
    args = p.parse_args()
    if args.self_test:
        return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not args.emit_example:
        p.error('Choose --self-test or --emit-example')
    with args.emit_example.open('x', encoding='utf-8') as out:
        out.write(lower(*example()))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

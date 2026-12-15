"""SkellForge factory planning contract (v1, non-executing).

Run: python -m skellforge.factory --benchmark skelliere --language skelllang --backend skellnative
This command plans only. It never emits DSP, compiles, installs, reserves IDs,
loads a plugin, or claims that a benchmark has passed. Adapters must later
provide capability and exact-build evidence before execution is enabled.
"""
from __future__ import annotations

import argparse
import json
import unittest
from dataclasses import asdict, dataclass

LANGUAGES = ('cpp', 'skelllang')
BACKENDS = ('juce', 'skellnative')
MODES = ('instant', 'professional', 'experimental')
GATES = ('identity_and_state', 'audio_reference_ab', 'dsp_regression',
         'realtime_cpu_latency', 'quick4_actual_ui', 'windows_vst3_validator',
         'fl_studio_host', 'independent_listening')
BENCHMARKS = {
    'skelliere': (
        'Build a complete modular vocal effects rack comparable to Skelliere.',
        ('serial_parallel_routing', 'reorderable_modules', 'pitch_correction',
         'eq', 'compression', 'saturation', 'multiband', 'doubler', 'chorus',
         'delay', 'reverb', 'stereo_imaging', 'limiting', 'latency_compensation',
         'tail_preservation', 'per_module_ui', 'preset_browser', 'state_recall'),
    ),
    'pitch-corrector': (
        'Build a complete professional automatic and graphical pitch corrector.',
        ('pitch_detection', 'voiced_unvoiced_detection', 'scale_quantization',
         'retune_speed', 'humanize', 'formant_preservation', 'pitch_shift',
         'low_latency_monitoring', 'graph_editing', 'pitch_tracking_display',
         'host_tempo_transport', 'automation', 'state_recall'),
    ),
}


@dataclass(frozen=True)
class FactoryPlan:
    schema_version: int
    prompt: str
    benchmark: str | None
    language: str
    backend: str
    mode: str
    required_capabilities: tuple[str, ...]
    required_gates: tuple[str, ...]
    unresolved: tuple[str, ...]
    status: str = 'planning_only'


def plan(*, prompt: str | None = None, benchmark: str | None = None,
         language: str = 'cpp', backend: str = 'juce',
         mode: str = 'professional') -> FactoryPlan:
    """Construct a deterministic request without silent backend fallback."""
    if language not in LANGUAGES or backend not in BACKENDS or mode not in MODES:
        raise ValueError('Unsupported language, backend, or mode')
    if benchmark is not None and benchmark not in BENCHMARKS:
        raise ValueError('Unknown benchmark')
    if prompt is not None and (not isinstance(prompt, str) or not prompt.strip()
                               or len(prompt) > 16384 or '\x00' in prompt):
        raise ValueError('Prompt must be nonempty, <=16384 characters, and NUL-free')
    if benchmark is None and prompt is None:
        raise ValueError('Provide a prompt or benchmark')
    capabilities: tuple[str, ...] = ()
    unresolved = ['capability_registry', 'backend_adapter', 'fresh_test_evidence']
    if benchmark is not None:
        default_prompt, capabilities = BENCHMARKS[benchmark]
        if prompt is None:
            prompt = default_prompt
        else:
            unresolved.append('interpret_additional_requirements')
        unresolved.append('new_benchmark_identity')
    else:
        unresolved.append('interpret_prompt')
    if language == 'skelllang':
        unresolved.append('compiler_feature_coverage')
    if backend == 'skellnative':
        unresolved.append('native_graph_and_host_coverage')
    if mode == 'instant':
        unresolved.append('precompiled_graph_and_safe_swap')
    return FactoryPlan(1, prompt, benchmark, language, backend, mode,
                       capabilities, GATES, tuple(unresolved))


class ContractTests(unittest.TestCase):
    def test_independent_targets(self):
        for language in LANGUAGES:
            for backend in BACKENDS:
                with self.subTest(language=language, backend=backend):
                    p = plan(benchmark='skelliere', language=language, backend=backend)
                    self.assertEqual((p.language, p.backend), (language, backend))
                    self.assertEqual(p.status, 'planning_only')
                    self.assertIn('fresh_test_evidence', p.unresolved)

    def test_benchmarks(self):
        rack = plan(benchmark='skelliere')
        pitch = plan(benchmark='pitch-corrector')
        self.assertIn('tail_preservation', rack.required_capabilities)
        self.assertIn('formant_preservation', pitch.required_capabilities)
        self.assertIn('graph_editing', pitch.required_capabilities)
        self.assertIn('new_benchmark_identity', rack.unresolved)
        self.assertEqual(rack.required_gates, pitch.required_gates)

    def test_unknown_prompt_is_not_implemented(self):
        p = plan(prompt='Make a new synth', mode='instant')
        self.assertEqual(p.required_capabilities, ())
        self.assertIn('interpret_prompt', p.unresolved)
        self.assertIn('precompiled_graph_and_safe_swap', p.unresolved)

    def test_additional_requirements(self):
        p = plan(benchmark='pitch-corrector', prompt='Add MIDI control')
        self.assertIn('interpret_additional_requirements', p.unresolved)
        self.assertIn('graph_editing', p.required_capabilities)

    def test_invalid_requests(self):
        for kwargs in ({}, {'prompt': ' '}, {'prompt': 'x' * 16385},
                       {'prompt': 'a\x00b'}, {'prompt': 'a', 'backend': 'auto'},
                       {'benchmark': 'unknown'}, {'prompt': 'a', 'language': 'python'},
                       {'prompt': 'a', 'mode': 'release'}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                plan(**kwargs)

    def test_deterministic_serialization(self):
        a = plan(benchmark='pitch-corrector', language='skelllang', backend='skellnative')
        b = plan(benchmark='pitch-corrector', language='skelllang', backend='skellnative')
        self.assertEqual(json.dumps(asdict(a)), json.dumps(asdict(b)))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prompt')
    parser.add_argument('--benchmark', choices=tuple(BENCHMARKS))
    parser.add_argument('--language', choices=LANGUAGES, default='cpp')
    parser.add_argument('--backend', choices=BACKENDS, default='juce')
    parser.add_argument('--mode', choices=MODES, default='professional')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args()
    if args.self_test:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(ContractTests)
        return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1
    try:
        request = plan(prompt=args.prompt, benchmark=args.benchmark,
                       language=args.language, backend=args.backend, mode=args.mode)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(asdict(request), indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

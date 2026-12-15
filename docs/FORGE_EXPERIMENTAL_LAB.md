# Forge Experimental Lab (DEV)

Forge can now generate independent research kernels as well as use existing engines. The generator emits bounded C++ implementations of established DSP techniques (not a claim of mathematical novelty): antiderivative and numerical-integration saturation, linked peak/RMS compressor candidates, and TPT/RBJ bell EQ. The existing Forge memoryless tanh curve and actual pinned SkellCore master compressor are comparators. Each candidate is compiled separately. All settings are immutable during the test. The stereo contract, invalid-buffer rejection, rate/precision checks, block-partition equivalence and isolated channel tests precede objective comparisons.

The report retains per-candidate source/binary fingerprints, compiler, measurements, and timing including harness overhead. Saturation spectral comparisons exclude allowed odd harmonics and normalize to the measured fundamental; the segment-integrating variants change high-frequency amplitude and phase. Compression compares steady response, attack and release rather than declaring one envelope shape universally best. EQ checks fixed center gain and off-center response. No subjective winner, automatic shipping promotion, full automation, PDC certification or plugin export is claimed. A held-out real-vocal set, independent listening, native callback timings, allocations/sanitizers, additional architectures, and full VST3 wrapper must gate promotion. Existing products unchanged.

```sh
python -m skellforge.factory_lab --effect saturation --out lab-saturation
SKELLCORE_SOURCE=/path/to/exact-core-checkout python -m unittest discover -s tests -p test_factory_lab.py -v
```

## Optimization round

Cached ADAA reuses the exact previous antiderivative evaluation; the original implementation is retained. Peak/RMS LUT challengers use a precomputed binary exponent/mantissa reduction table, preserving the same detector and envelope rather than changing the target curve. The original per-sample versions and actual Core compressor remain comparators. Held-out dual-tone/step-burst fixtures require exact cached ADAA parity and bounded absolute error for LUT variants. Timing is non-gating and includes ctypes overhead; table storage and extra preparation cost must be accounted for. No automatic promotion.

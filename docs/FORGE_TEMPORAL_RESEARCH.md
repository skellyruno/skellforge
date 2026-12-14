# Independent temporal / pitch research

Original generated C++ kernels: linear/cubic delay, sine/quadrature chorus,
Hadamard/Householder four-line feedback-delay reverb, and a YIN-style
monophonic detector driving a dual-head pitch-shift prototype. The two
spatial matrix choices are orthogonal feedback mixers. This is independent
code using established DSP techniques, not a mathematical novelty claim.
Buffers allocate during construction only; no comprehensive allocator or
callback deadline proof is claimed. Fixed creation settings. Delay,
chorus and reverb can be selected in the hybrid compiler; pitch is
explicitly blocked there because wet group delay is variable, there is no
formant preservation, and PDC has not been qualified. Pitch measurements
separate detector cents error, correction ratio and actual output spectral
peak. A failed output gate is retained in the report instead of claiming
a usable pitch corrector. No original plugin is replaced.

```sh
python -m skellforge.factory_temporal --effect pitch --out pitch-research
FORGE_TEMPORAL_REPORT=temporal.json python -m unittest discover -s tests -p test_factory_temporal.py -v
```

The compiled synthetic checks are not listening tests or comparisons against
the actual SkellFlang/SkellyTune product. Continuous automation, preset
state, native wrapper, UI and FL Studio acceptance remain future gates.

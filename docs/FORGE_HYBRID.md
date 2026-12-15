# Forge hybrid vocal compiler (DEV)

Generate a seven-effect serial stereo chain combining the pinned existing SkellyTune, SkellFlang and SkellCore spatial effects with independently generated TPT bell EQ, LUT compressor and cached ADAA saturation. Every stage comes from its existing reviewed generator. Source isolation prevents C++ ODR collisions; unique C ABI symbols and a bounded prepared wrapper process blocks in-place after the first stage. The generated manifest distinguishes reused adjustable parameters from immutable experimental settings. No separate heap buffers are allocated by the wrapper during processing. The runtime reports the sum of the backend-declared integer latencies; segment-average ADAA has fractional phase coloration, not an integer PDC claim.

```sh
python -m skellforge.factory_hybrid --spec examples/forge-hybrid-vocal.json --out new-vocal-chain
SKELLCORE_SOURCE=/local/core SKELLFLANG_SOURCE=/local/flang python -m unittest discover -s tests -p test_factory_hybrid.py -v
```

The compiled test compares the assembled chain against separately invoked stages at four sample rates and both precisions; this checks orchestration, not vocal quality or pitch accuracy. Original candidates are not live-automatable yet. No VST3 wrapper, presets, UI, physical DAW, latency impulse qualification, full real-time allocation check, full rack or release certification. Existing plugins and previous generators remain unchanged.

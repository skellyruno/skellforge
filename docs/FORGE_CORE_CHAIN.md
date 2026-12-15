# Pinned SkellCore frame-chain adapter

The existing scalar/parallel Forge graph and verified native pilots remain unchanged. This new opt-in stereo serial graph calls existing SkellCore master compressor and shelf filters, FDN reverb and SkellyTune backend from exact revision 6d3fd06b82225ab8f831510b7e46e7349526bcc6. It does not duplicate those algorithms. Frame processing preserves stereo-linked dynamics and cross-channel reverb. Gain, compressor amount/threshold/ratio, shelf frequency/gain and reverb wet mix use existing 15–20 ms SkellCore smoothing; compressor attack/release are creation-time values because the existing prepare resets the detector. Pitch uses the backend's fixed-latency mode, and exports the actual declared latency. It is not a new pitch algorithm or a low-CPU qualification. Reverb decay/damping and pitch controls step at serialized span boundaries. No concurrent parameter mutation, state format, native host binding or arbitrary language interpreter is claimed.

Generate:
```sh
python -m skellforge.factory_core_chain --spec examples/forge-core-channel.json --out new-channel
```

Qualification requires the exact local SkellCore checkout:
```sh
SKELLCORE_SOURCE=/path/to/skellcore-vst-template SKELLFLANG_SOURCE=/path/to/skell-flang-vst python -m unittest discover -s tests -p test_factory_core_chain.py -v
```

The ABI is deliberately different from the scalar graph and only admits 8–192 kHz; never attach it to the zero-latency pilot without a host adapter that negotiates actual latency, queues automation and handles supported rates. The follow-up adds the existing SkellFlang fractional-delay primitive and exact chorus mode from pinned revision 029d888a9efc80ddb1653b7d8053ae5d45fb8fdb. The echo adapter is a new bounded feedback chain around that primitive, not Skellay; private Skellay source is untouched. Chorus prepares the full EngineBank, so per-instance memory and sustained CPU qualification remain outstanding. Echo delay-time movement can intentionally pitch-shift the wet signal. Both have smoothed wet mix. No production plugin migration.

# One-command local qualification

```sh
python -m skellforge.factory_qualify --prompt "Build a plugin with EQ, compressor and saturation" --out new-effect
```

Uses only an installed Linux C++ compiler and reviewed original-live generators. Compiles the serial reference and optional fused candidate. Separate bounded Python worker loads each binary and fingerprints 16 deterministic rate/precision/block fixtures, including normalized events and invalid-event rejection. Candidate requires exact matching hashes and repeated 5% speed margin. Compile/worker failure retains reference, with failure reason recorded. Reference failure stops export. Existing directories are refused, project UUID is explicit or generated once. Outputs actual portable DEV library, source, project, manifest, report and compiler logs. Not a Windows VST3 exporter, not general repair of arbitrary source, not a listening, real-time deadline or release gate. No dependencies fetched or production products changed.

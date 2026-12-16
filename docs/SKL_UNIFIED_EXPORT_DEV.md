# SKL unified gain export (DEV)

`python -m skellforge skl-gain-export manifest.json NewGain --skl-root /absolute/trusted/SKL --skl-rev <full-clean-commit-sha>`

The trusted operator supplies an existing immutable checkout at a full commit SHA; no automatic downloads, installs or project-controlled code loading. R40 original `c7334b6ac6278b4d0f6aa8e42ee14f50853f6e97`, consolidated source `d1467a4f23be5b7989938a1ec4d8f6c8e2882095`. The copied client is byte-identical to the tested SKL boundary. Two client regression tests and a real pinned-checkout subprocess export passed on Linux; the full Forge CLI application at this new head has not yet been run. One gain manifest produces qualified experimental native SKL, VST3 and CLAP together, common mono contract, no automatic production promotion. General graph export, graphical integration, Windows and physical DAW qualification remain outstanding.

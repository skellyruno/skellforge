# Shared visual identity contract

Generic and Signal manifests retain `host_state_fingerprint`; Unified products retain `state_fingerprint`. The visual layer uses a common read-only accessor, rejects conflicting/malformed identities and never rewrites the original manifest, serialized preset, parameter IDs or graph. Unified Layout Kit candidate is now supported at model/API level; four new tests and four prior designed-export tests passed locally. Existing generic native qualification scope remains unchanged. No unified Studio editing workflow or Windows custom unified VST3 qualification is claimed.

Prior exact Forge head 2000b2800ab106675adf2a3d1816f99e4be8b1b9: 228 CLI tests passed separately on Linux and Windows, Studio desktop and Windows executable workflows passed. Private JUCE smoke remains blocked by absent owner-managed SKELLCORE_READ_TOKEN. Existing production/release branches protected.

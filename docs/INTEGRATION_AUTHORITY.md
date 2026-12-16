# Integration authority and release gates

- Active Forge development: PR #38, stacked on #37 → #34 → #33. Consolidates #31's dependency doctor and #36's read-only Signal/Relay APIs by carrying forward their source, tests and docs, without reverting the newer Forge CLI.
- Companion Native: skellyruno/skellnative#11, stacked on #10. Native layout ABI remains opt-in and unadvertised until layout-bearing loaded plugin qualification passes.
- Compiler: skellyruno/skelllang#7; Quick4: skellyruno/quick4#1. Follow exact qualified heads, not old archive names. No production release branch promoted by this audit.
- Keep existing PRs until their unique changes and exact-head validation are reconciled. Separate spatial research and other independent work remain protected.
- Shared contract responsibilities: Forge owns design/import and evidence; Lang owns compiler semantics; Native owns host/DSP ABI; Quick4 owns capture evidence. A label, preview, graph, or performance prediction does not establish native behavior. Preserve stable parameter IDs and state identity.
- Private CI dependency: repository owner must configure `SKELLCORE_READ_TOKEN` (fine-grained read-only Contents access to skellcore-vst-template). Use GitHub secret settings; never commit, print, send to the assistant, or place it in build artifacts. Same-repository trusted jobs only; fork builds without access must fail clearly. This workflow has no power to provision that credential. Checkout verifies the existing pinned commit and does not persist credentials.
- Release gates: complete exact-head CI, native layout-bearing VST3 validator and editor interaction/capture, state/parameter parity, physical Windows/FL Studio stress and listening approval. Keep existing main/release history unchanged. No private offline archives in GitHub.
- GitHub first: code, tests and handoffs in current integration branches; no unsolicited downloads. Preserve unique evidence and offline assets in private Library. No duplicate build workflows; extend existing checks and cancel only superseded PR builds.

Prior audit: [DEVELOPMENT_CONSOLIDATION_AUDIT.md](DEVELOPMENT_CONSOLIDATION_AUDIT.md).

# Automatic search checkpoint

The compressor research search compiles six table widths (3–8 mantissa bits),
measures maximum absolute sample error against the exact non-LUT implementation
on identical tuning fixtures, selects the smallest table meeting a 2e-5
error limit, and separately validates that width on new settings, seed and
sample rates. The full candidate reports retain failures and timings. Timing
is informational, not a real-time callback benchmark or a selection criterion.
The selected width is not silently installed in released engines. A six-stage
all-original graph is compiled without SkellCore/Flang C++ dependencies to
verify independent synthesis, in-place processing, block partition equivalence
and wet tails. Experimental pitch remains excluded from this graph until
variable-delay compensation and voice quality are qualified.

## Failed first selection and correction

Run 49283668961 rejected the 5-bit peak candidate: unseen max absolute error 3.805404e-5 exceeded 2e-5. The 5-bit RMS candidate passed (1.149804e-5 maximum). Retain those formerly held-out settings/seed/rates as a tuning regression, require a 2x tuning safety margin (1e-5), and qualify on a new held-out threshold/ratio/attack/release, seed and rates. A failed holdout remains a failed gate; preserve its report and run the independent-chain test separately. No shipping promotion.

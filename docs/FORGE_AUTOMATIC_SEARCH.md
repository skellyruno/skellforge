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

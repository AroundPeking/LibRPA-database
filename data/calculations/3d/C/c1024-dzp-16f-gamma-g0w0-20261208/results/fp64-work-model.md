# Estimated FP64 throughput for the C1024 DZP benchmark

The Γ-only G0W0 job used 64 assigned gfx906 DCUs and 16 minimax frequencies.
The driver reports 390,144 retained coefficient tiles across all ranks,
13 AOs and 61 auxiliary functions per atom, and full Γ Green-function
and screened-interaction support. The LibRPA executable and LibGDLA library
SHA-256 match the C512 DZP 16-frequency benchmark. Use its real atom-pair
operation convention on the independently verified C1024 input sizes.

Let N = 1024, C = 390144, a = 13, u = 61, L = 2a³u, and H = 2a²u².
The real matrix product convention is 2mnk FLOPs. One two-sign χ₀ call and
one EXX or signed CWCG contraction each count 6NCL + (2NC + 2N²)H FLOPs.
The χ₀, EXX and Σc stages have 16, 1 and 32 such calls, respectively.
The Wc model counts three products, one Cholesky factorization and two
triangular solves per frequency, plus two Coulomb square-root reconstruction
products. At order n = Nu = 62464, that is [16 × (6 + 1/3 + 2) + 4] n³ FLOPs.
The two DCU eigensolver intervals (559.7665 s combined) are
included in Wc wall time and excluded from its modeled operations. The
operation count also omits auxiliary work such as Fourier transforms, Green
function generation, copies and reductions.

Divide each modeled workload by the full rank-zero stage wall time and
64 physical DCUs. The nominal reference is 6.9632 TFLOP/s/DCU for 64 CUs at
1.70 GHz and 64 FP64 FLOPs/CU/cycle. [Guo et al., §2.5](https://doi.org/10.1007/s11227-024-06234-2)
describe the SIMD FP64 rate on a related 60-CU variant. The single-device
benchmark confirmed 64 CUs and the nominal 1.70 GHz clock on the tested
gfx906 device. See [the DGEMM benchmark](dgemm-reference.md) for the measured
denominator and its timing scope.

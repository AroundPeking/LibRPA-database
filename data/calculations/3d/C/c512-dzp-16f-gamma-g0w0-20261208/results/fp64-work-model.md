# Estimated FP64 throughput for the C512 DZP benchmark

The 16-frequency, Γ-only G0W0 run used 16 assigned Hygon DCUs. The
benchmark estimates an average per assigned device over each full phase.
For each row in `fp64-phase-estimates.csv`, divide modeled FLOPs by the
measured phase wall time and 16 devices. Divide that rate by the nominal
reference of 6.9632 TFLOP/s per DCU to obtain the percentage of peak.
The reference assumes 64 compute units per DCU and a 1.70 GHz clock.
The 64 FP64 FLOPs per compute unit per cycle use the four SIMD groups
described by [Guo et al., §2.5](https://link.springer.com/article/10.1007/s11227-024-06234-2).
The paper's device has 60 compute units. The 64-unit normalization here
is the nominal configuration used in the benchmark model.

## Counted operations

The calculation used 512 atoms, 160,768 retained coefficient tiles, and
13 AO and 61 auxiliary functions per atom. Let those three latter counts
be C, a, and u, and let N be the atom count. The real matrix product count
uses 2mnk FLOPs. Define L = 2a³u and H = 2a²u².

- χ₀ includes 16 calls, each with both signs of the Green function. Each
  call counts 6NCL + (2NC + 2N²)H FLOPs.
- EXX includes one exchange contraction. Σc includes 32 signed CWCG
  contractions. Each counts 4NCL + 2NC(L + H) + 2N²H FLOPs.
- Wc counts three matrix products, one Cholesky factorization, and two
  triangular solves per frequency, plus two Coulomb square-root
  reconstruction products. With n = Nu this is
  [16 × (6 + 1/3 + 2) + 4] n³ FLOPs.

The modeled work omits the two Coulomb eigensolves, whose combined
181.19 seconds remain in the Wc wall time. The model also excludes
auxiliary work such as Green-function generation, Fourier transforms,
copies, and reductions. All rates use the full measured phase wall time.

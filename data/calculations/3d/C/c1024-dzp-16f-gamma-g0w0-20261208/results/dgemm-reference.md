# Measured single-DCU FP64 DGEMM

Slurm job 23591541 completed in 00:00:32 on one assigned Hygon DCU, Device 66a1, gfx906, 64 CUs at nominal 1.70 GHz; DTK 25.04.3.
The hipBLAS DGEMM call dispatches to rocBLAS. Two warm-ups preceded five
HIP-event timed iterations for each square size. Operands stayed on the
device during timing. The benchmark passed its nine-element checks for
each matrix size. The reference is the highest throughput calculated from
the five-trial median among the tested sizes, **5.119517 TFLOP/s/DCU**
at 6144³. The complete timings and medians are in the adjacent CSVs.
This is a separate single-DCU baseline. The C1024 rates are averages per
assigned DCU over the full elapsed stage, including communication and setup.

Peak sampled node RAM was 3.418 GiB and device VRAM was 3.494 GiB.
Linked library SHA-256 values:

- `libhipblas.so.2`: `5f54bab781bc08e75cc1963500d0985e2f3413a4553fac0d58d3d96b7c61cb49`
- `librocblas.so.4`: `b6f5b29e8fb61106e394fcf0510b78ff3349df04fe5b176e18a8d8b2da5e491a`

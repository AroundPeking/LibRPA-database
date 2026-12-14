#!/bin/bash
#SBATCH -p regular
#SBATCH -N 1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=56
#SBATCH --mem=180G
#SBATCH -t 24:00:00
#SBATCH -o /HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/ferpa_chi0_e3/slurm_%x_%j.out
#SBATCH -e /HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/ferpa_chi0_e3/slurm_%x_%j.err

set -euo pipefail
ulimit -s unlimited
module load intel-oneapi-2021/compiler-rt/latest || true
module load intel-oneapi-2022/tbb/latest || true
module load intel-oneapi-2021/compiler/latest || true
module load intel-oneapi-2021/mpi/latest || true
module load intel-oneapi-2022/mkl/latest || true
module load gnu/10.2.0 || true

export LD_LIBRARY_PATH="/HPC/software/elpa/elpa-2025.06.002_OpenMP_impi/lib:/HPC/software/libxc/libxc-6.0.0-cmake/lib64:/HPC/software/fftw/fftw-3.3.10/lib:${LD_LIBRARY_PATH:-}"
export OMP_NUM_THREADS=28
export MKL_NUM_THREADS=28
export OMP_PROC_BIND=close
export OMP_PLACES=cores
unset LIBRPA_DIAG_STOP_AFTER_TAU0

export ABACUS_STERNHEIMER_FE_ELEMENTS=3
export ABACUS_STERNHEIMER_FE_ORDER=4
export ABACUS_STERNHEIMER_FE_QUAD=5
export ABACUS_STERNHEIMER_FE_TOL=1e-5
export ABACUS_STERNHEIMER_FE_MAX_ITER=500

CDIR="/HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888"
WDIR="$CDIR/ferpa_chi0_e3"
OUT_CHI0="$WDIR/chi0_ibz"
BIN="/HPC/ghj/abacus-master-ghj/build/abacus_std_para"
mkdir -p "$OUT_CHI0"

run_one_q() {
  local q="$1"
  if [ -s "$OUT_CHI0/v1_sternheimer_chi0_iq_${q}_ifreq_16_rank0.dat" ]; then
    echo "[SKIP] q=${q} already done"
    return 0
  fi
  local qdir="$WDIR/q_${q}"
  rm -rf "$qdir"
  mkdir -p "$qdir"
  cd "$qdir"
  for f in STRU KPT frequency_grid.dat tfgrid.txt *.upf *.orb; do
    for src in "$CDIR"/$f; do
      [ -e "$src" ] && ln -sf "$src" .
    done
  done
  grep -Ev "^(out_mat_hs2|out_mat_r|out_mat_xc|out_chg)\b" "$CDIR/INPUT" > ./INPUT
  cat >> ./INPUT << INPEOF

out_sternheimer_librpa         1
sternheimer_nfreq              16
sternheimer_q_index            ${q}
sternheimer_delta              1
sternheimer_delta_virtual_source ks_bands
sternheimer_delta_max_states   0
sternheimer_delta_norm_tol     1e-10
sternheimer_response_discretization fe
sternheimer_frequency_grid_file frequency_grid.dat
INPEOF

  echo "[START] q=${q} on $(hostname) at $(date -Iseconds)"
  "$BIN" > run.log 2>&1
  local rc=$?
  if [ "$rc" -ne 0 ] || [ ! -s "OUT.librpa/v1_sternheimer_chi0_iq_${q}_ifreq_16_rank0.dat" ]; then
    echo "[FAIL] q=${q} rc=${rc} at $(date -Iseconds)"
    return 1
  fi
  cp -f OUT.librpa/v1_sternheimer_chi0_iq_${q}_ifreq_*_rank0.dat "$OUT_CHI0/"
  if [ ! -s "$OUT_CHI0/STERNHEIMER_ABFS_CHANNELS.dat" ] && [ -s "STERNHEIMER_ABFS_CHANNELS.dat" ]; then
    cp -f STERNHEIMER_ABFS_CHANNELS.dat "$OUT_CHI0/"
  fi
  # Keep q_2 OUT.librpa (only coulomb + bz_sampling_out) once for symmetry expansion, clean others
  if [ "$q" -eq 2 ]; then
    mkdir -p "$WDIR/ref_coul"
    cp -f OUT.librpa/v1_coulomb_full_iq_*_rank0.dat OUT.librpa/v1_coulomb_cut_iq_*_rank0.dat OUT.librpa/bz_sampling_out "$WDIR/ref_coul/" 2>/dev/null || true
  fi
  rm -rf OUT.ABACUS OUT.librpa
  echo "[DONE] q=${q} at $(date -Iseconds)"
}

# Run 2 q-points concurrently (2 x 28 cores = 56 cores, 1 per NUMA socket)
MAX_PAR=2
pids=()
for q in $Q_SUBSET; do
  run_one_q "$q" &
  pids+=($!)
  while [ "$(jobs -rp | wc -l)" -ge "$MAX_PAR" ]; do
    sleep 5
  done
done

FAIL=0
for pid in "${pids[@]}"; do
  wait "$pid" || FAIL=1
done
echo "[CHUNK DONE] Q_SUBSET=[$Q_SUBSET] FAIL=${FAIL} at $(date -Iseconds)"
exit "$FAIL"

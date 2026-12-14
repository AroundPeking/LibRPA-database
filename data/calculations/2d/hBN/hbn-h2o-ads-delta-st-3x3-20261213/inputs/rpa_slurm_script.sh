#!/bin/bash
set -euo pipefail
SYS=${1:?species: ads|slab|h2o}
shift
IQS=("$@")
if [ ${#IQS[@]} -eq 0 ]; then echo "Usage: $0 sys iq1 [iq2 ...]"; exit 2; fi

ROOT=$HOME/hbn_fe_m9/hbn3x3_dzp_k331_20261208
ABACUS=$ROOT/bin/abacus_std_para.fp64fb
LIBRPA=$ROOT/bin/chi0_main_finish.exe
if [ ! -x "$LIBRPA" ]; then
  LIBRPA=$HOME/ghj_ml_gw/bin_metal_unified/chi0_main.exe
fi

G=/HPC/software
O=/HPC/software
MKL24=/HPC/software
export PATH=$G/bin:$O/bin:$PATH
export LD_LIBRARY_PATH=$MKL24/lib:$O/lib:$G/lib64:$HOME/hbn_fe_m9/extlib:${LD_LIBRARY_PATH:-}
export OPAL_PREFIX=$O
unset MKL_DYNAMIC LIBRPA_DIAG_STOP_AFTER_TAU0

NTHR=${FE_NTHR:-128}
LB=${FE_LB:-4}
SUM=$ROOT/fe_15x15x16/summary_fp64fb.log

for IQ in "${IQS[@]}"; do
  D=$ROOT/fe_15x15x16/prod_${SYS}_q${IQ}
  mkdir -p "$D"
  if [ -f "$D/librpa.out" ] && grep -q "Total Sternheimer EcRPA:" "$D/librpa.out"; then
    ec=$(grep "Total Sternheimer EcRPA:" "$D/librpa.out" | tail -n 1)
    echo "[SKIP] prod_${SYS}_q${IQ} | $ec" | tee -a "$SUM"
    continue
  fi

  cp -f "$ROOT/inputs/$SYS/INPUT" "$ROOT/inputs/$SYS/STRU" "$ROOT/inputs/$SYS/KPT" "$D/"
  cd "$D"
  rm -rf OUT.librpa STERNHEIMER* stderr.log stdout.log librpa.out librpa.err librpa.d

  sed -i "s/^cal_force[[:space:]]\+1/cal_force 0/" INPUT
  sed -i "s/^sternheimer_q_index[[:space:]]\+[0-9]\+/sternheimer_q_index ${IQ}/" INPUT
  if [ "$IQ" -ne 1 ]; then
    sed -i "s/^rpa_out_vel[[:space:]]\+1/rpa_out_vel 0/" INPUT
    sed -i "s/^out_mat_hs2.*/out_mat_hs2 0/" INPUT
    sed -i "s/^out_mat_r.*/out_mat_r 0/" INPUT
  fi

  echo "[START] prod_${SYS}_q${IQ} job=${SLURM_JOBID:-local} thr=${NTHR} lb=${LB} at $(date -Is)" | tee -a "$SUM"
  /usr/bin/time -f "FE_WALL_S=%e MAXRSS_KB=%M" \
    env OMP_NUM_THREADS=$NTHR MKL_NUM_THREADS=1 OMP_PROC_BIND=spread OMP_PLACES=cores \
    ABACUS_STERNHEIMER_PERIODIC_STRICT2D=1 \
    ABACUS_STERNHEIMER_FE_DIAG=1 \
    ABACUS_STERNHEIMER_FE_NX=15 ABACUS_STERNHEIMER_FE_NY=15 ABACUS_STERNHEIMER_FE_NZ=16 \
    ABACUS_STERNHEIMER_FE_Z_CENTER=0.58 \
    ABACUS_STERNHEIMER_FE_GRADED_Z_HALF_WIDTH=0.25 \
    ABACUS_STERNHEIMER_FE_GRADE_XY=0 \
    ABACUS_STERNHEIMER_FE_TOL=1e-5 \
    ABACUS_STERNHEIMER_FE_CHANNEL_SVD_TOL=1e-5 \
    ABACUS_STERNHEIMER_FE_FP32_PROJ=1 \
    ABACUS_STERNHEIMER_FE_LOCAL_BATCH=${LB} \
    ABACUS_STERNHEIMER_FE_PROFILE=1 \
    "$ABACUS" > stdout.log 2> stderr.log

  grep "FE-PROF" stderr.log | tail -n 1 | tee -a "$SUM" || true
  grep "FE-PERIODIC" stderr.log | tail -n 1 | tee -a "$SUM" || true

  ln -sf band_out.txt OUT.librpa/band_out
  ln -sf stru_out.txt OUT.librpa/stru_out
  if [ -f "OUT.librpa/v1_sternheimer_coulomb_iq_${IQ}_rank0.dat" ]; then
    COUL_PREFIX="v1_sternheimer_coulomb_iq_"
  else
    ln -sfn "$D/v1_coulomb_full_iq_${IQ}_rank0.dat" "OUT.librpa/v1_coulomb_full_iq_${IQ}_rank0.dat"
    COUL_PREFIX="v1_coulomb_full_iq_"
  fi

  if [ "$IQ" -eq 1 ]; then
    QWEIGHT="0.1111111111111111"
    USE_GAMMA="true"
    REPLACE_HEAD="true"
    EXTRA_GAMMA="rpa_headwing_mode = qavg
rpa_headwing_body_start = -1
input_preset = abacus-legacy
prefix_velocity = velocity_matrix"
  else
    QWEIGHT="0.2222222222222222"
    USE_GAMMA="true"
    REPLACE_HEAD="false"
    EXTRA_GAMMA=""
  fi

  cat > librpa.in <<LIBEOF
task = sternheimer_rpa
input_dir = ./OUT.librpa/
output_level = info

prefix_coul_full = ${COUL_PREFIX}
prefix_lri_coeff = v1_Cs_data_
prefix_sternheimer_chi0 = v1_sternheimer_chi0_iq_
fn_basis_wfc = basis_wfc_out
fn_basis_aux = basis_aux_out
version_coul_reader = 1
version_lri_reader = 1

sternheimer_iq = ${IQ}
sternheimer_qweight = ${QWEIGHT}
use_rpa_gamma = ${USE_GAMMA}
nfreq = 12
option_dielect_func = 3
replace_w_head = ${REPLACE_HEAD}
sqrt_coulomb_threshold = 1e-10
use_2d_dielectric = true
use_pyatb = false

parallel_routing = libri
use_shrink_abfs = false
use_shrink_chi = false
use_symmetry_rpa = false
use_kpara_scf_eigvec = false
${EXTRA_GAMMA}
LIBEOF

  env OMP_NUM_THREADS=16 MKL_NUM_THREADS=16 "$LIBRPA" > librpa.out 2> librpa.err
  ec=$(grep "Total Sternheimer EcRPA:" librpa.out | tail -n 1 || echo "NO_ECRPA")
  nneg=$(grep -c "filters negative Coulomb eigenvalue" librpa.out || true)
  echo "[DONE] prod_${SYS}_q${IQ} at $(date -Is) | nneg=${nneg} | ${ec}" | tee -a "$SUM"
done

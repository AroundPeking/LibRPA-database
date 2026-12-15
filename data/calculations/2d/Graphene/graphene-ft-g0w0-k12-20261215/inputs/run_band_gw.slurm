#!/bin/bash
#SBATCH -J gr_band256
#SBATCH -p amd_m9_768
#SBATCH -N 1
#SBATCH -n 16
#SBATCH -c 16
#SBATCH -t 04:00:00
#SBATCH -o /HPC/
#SBATCH -e /HPC/
set -euo pipefail

W=$HOME/ghj_ml_gw
G=/HPC/
O=/HPC/
MKL24=/HPC/
export PATH=$G/bin:$O/bin:$PATH
export LD_LIBRARY_PATH=$W/build_master_ghj/src:$MKL24/lib:$O/lib:$G/lib64
export OPAL_PREFIX=$O
unset OMP_PROC_BIND OMP_PLACES LIBRPA_DIAG_STOP_AFTER_TAU0

cd "/HPC/

echo "=== [1/3] ABACUS dense band-path NSCF (Graphene) ==="
export OMP_NUM_THREADS=64
export MKL_NUM_THREADS=64
mpirun -np 1 --bind-to none "$HOME/work/abacus_mghj/build/abacus_std_para" > nscf_band.log 2>&1

echo "=== [2/3] Preprocess ABACUS band files for LibRPA ==="
(cd OUT.librpa && python3 "$W/mghj_20261110/preprocess_abacus_for_librpa_band.py" -d "../OUT.Graphene")
for req in band_kpath_info band_KS_eigenvalue_k_00001.txt band_KS_eigenvector_k_00001.txt band_vxc_k_00001.txt velocity_matrix vxc_out thermal_response_ir.dat thermal_gw_ir.dat; do
  test -s "OUT.librpa/$req" || { echo "PREFLIGHT FAIL: missing OUT.librpa/$req"; exit 1; }
done
echo "Preflight OK: band_kpath_info header = $(head -n 1 OUT.librpa/band_kpath_info)"

echo "=== [3/3] LibRPA master_ghj dense GW band (Graphene) ==="
export OMP_NUM_THREADS=16
export MKL_NUM_THREADS=16
mpirun -np 16 --map-by ppr:16:node:PE=16 --bind-to core "$W/build_master_ghj/chi0_main.exe" > librpa.log 2>&1
echo "=== GW BAND DONE (Graphene) ==="

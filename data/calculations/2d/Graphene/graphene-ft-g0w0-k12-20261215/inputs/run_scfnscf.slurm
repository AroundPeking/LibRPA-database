#!/bin/bash
#SBATCH -J gr_otf
#SBATCH -p amd_m9_768
#SBATCH -N 1
#SBATCH -n 16
#SBATCH -c 8
#SBATCH -t 06:00:00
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
echo "=== [1/3] ABACUS SCF (Graphene) ==="
cp INPUT_scf INPUT
export OMP_NUM_THREADS=16
export MKL_NUM_THREADS=16
mpirun -np 8 --map-by slot:PE=16 --bind-to core "$HOME/work/abacus_mghj/build/abacus_std_para" > scf.log 2>&1

echo "=== [2/3] ABACUS NSCF + otf_2c_lri (Graphene) ==="
cp INPUT_nscf INPUT
rm -rf OUT.librpa
export OMP_NUM_THREADS=64
export MKL_NUM_THREADS=64
mpirun -np 1 --bind-to none "$HOME/work/abacus_mghj/build/abacus_std_para" > nscf_otf.log 2>&1

cp "$W/case/cu_abacus_k888_otf/OUT.librpa/thermal_response_ir.dat" ./OUT.librpa/
cp "$W/case/cu_abacus_k888_otf/OUT.librpa/thermal_gw_ir.dat" ./OUT.librpa/
python3 "$W/case/prep_abacus_metal_preflight.py" "/HPC/ "Graphene"

echo "=== [3/3] LibRPA master_ghj (b4bff190) GW (Graphene) ==="
export OMP_NUM_THREADS=8
export MKL_NUM_THREADS=8
mpirun -np 16 --map-by slot:PE=8 --bind-to core "$W/build_master_ghj/chi0_main.exe" > librpa.log 2>&1
echo "=== ALL DONE (Graphene) ==="

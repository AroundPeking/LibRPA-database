#!/bin/bash
#SBATCH -J gr_gw2
#SBATCH -p amd_m9_768
#SBATCH -N 1
#SBATCH -n 16
#SBATCH -c 8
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
export OMP_NUM_THREADS=8
export MKL_NUM_THREADS=8
mpirun -np 16 --map-by slot:PE=8 --bind-to core "$W/build_master_ghj/chi0_main.exe" > librpa.log 2>&1
echo "=== GW DONE (Graphene) ==="

#!/bin/bash
#SBATCH -J unified_verify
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
export LD_LIBRARY_PATH=$W/bin_metal_unified:$MKL24/lib:$O/lib:$G/lib64:${LD_LIBRARY_PATH:-}
export OPAL_PREFIX=$O
export OMP_NUM_THREADS=8
export MKL_NUM_THREADS=1
export OMP_MAX_ACTIVE_LEVELS=1
unset OMP_PROC_BIND OMP_PLACES

cd "/HPC/
rm -f librpa.log
mpirun -np 16 --map-by slot:PE=8 --bind-to core "$W/bin_metal_unified/chi0_main.exe" > librpa.log 2>&1

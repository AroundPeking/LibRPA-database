#!/bin/bash
#SBATCH -J mnf2_qsgw
#SBATCH -p 640
#SBATCH -N 1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=48
#SBATCH -o slurm_%j.out
#SBATCH -e slurm_%j.err
set -euo pipefail
source /HPC/oml-66-20261201.sh
export OMP_NUM_THREADS=48 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 I_MPI_HYDRA_BOOTSTRAP=fork
unset LIBRPA_DIAG_STOP_AFTER_TAU0
cd /HPC/qsgw_a0e11bdf
echo "=== START MnF2 QSGW (LibRPA a0e11bdf) ==="; date
mpiexec.hydra -n 1 /HPC/chi0_main.exe > librpa.out 2>&1
echo "=== DONE MnF2 QSGW ==="; date

#!/bin/bash
#SBATCH -J ZnO_clean_Vfull
#SBATCH -p regular
#SBATCH -N 1
#SBATCH -n 1
#SBATCH --cpus-per-task=56
#SBATCH --mem=160G
#SBATCH --exclude=HPC-node
#SBATCH -t 01:00:00
#SBATCH -o /HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/ref_coul_clean_run/slurm-%j.out
#SBATCH -e /HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/ref_coul_clean_run/slurm-%j.err

set -e
module load gnu/10.2.0 2>/dev/null || true
export LD_LIBRARY_PATH=/HPC/software/elpa/elpa-2025.06.002_OpenMP_impi/lib:/HPC/software/libxc/libxc-6.0.0-cmake/lib64:/HPC/software/fftw/fftw-3.3.10/lib:$LD_LIBRARY_PATH
export OMP_NUM_THREADS=56
export MKL_NUM_THREADS=56
export OMP_STACKSIZE=512M
cd "/HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/ref_coul_clean_run"
mpirun -n 1 "/HPC/try/exx/LibRI_paper/soft/abacus-ewald-3d-gamma-fix-20261202/install/bin/abacus" > run.log 2>&1

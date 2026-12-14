#!/bin/bash
#SBATCH -J ZnO_band_nscf
#SBATCH -p regular
#SBATCH -N 1
#SBATCH -n 1
#SBATCH --cpus-per-task=56
#SBATCH --mem=160G
#SBATCH --exclude=HPC-node
#SBATCH -t 00:15:00
#SBATCH -o /HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/band_nscf_dense/slurm-%j.out
#SBATCH -e /HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/band_nscf_dense/slurm-%j.err

set -e
module load gnu/10.2.0 2>/dev/null || true
export LD_LIBRARY_PATH=/HPC/software/elpa/elpa-2025.06.002_OpenMP_impi/lib:/HPC/software/libxc/libxc-6.0.0-cmake/lib64:/HPC/software/fftw/fftw-3.3.10/lib:$LD_LIBRARY_PATH
export OMP_NUM_THREADS=56
export MKL_NUM_THREADS=56
unset LIBRPA_DIAG_STOP_AFTER_TAU0

cd /HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/band_nscf_dense
mpirun -n 1 /HPC/try/exx/LibRI_paper/soft/abacus-ewald-3d-gamma-fix-20261202/install/bin/abacus > run.log 2>&1

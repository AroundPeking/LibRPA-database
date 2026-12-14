#!/bin/bash
#SBATCH -J ZnO_cln_e3_ns16
#SBATCH -p regular
#SBATCH -N 1
#SBATCH -n 1
#SBATCH --cpus-per-task=56
#SBATCH --mem=160G
#SBATCH --exclude=HPC-node
#SBATCH -t 06:00:00
#SBATCH -o /HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/fegw_dst_clean/ZnO_cln_e3_ns16/slurm-%j.out
#SBATCH -e /HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/fegw_dst_clean/ZnO_cln_e3_ns16/slurm-%j.err

set -e
module load gnu/10.2.0 2>/dev/null || true
export LD_LIBRARY_PATH=/HPC/software/elpa/elpa-2025.06.002_OpenMP_impi/lib:/HPC/software/libxc/libxc-6.0.0-cmake/lib64:/HPC/software/fftw/fftw-3.3.10/lib:$LD_LIBRARY_PATH
export OMP_NUM_THREADS=56
export MKL_NUM_THREADS=56
export OMP_STACKSIZE=512M
unset LIBRPA_DIAG_STOP_AFTER_TAU0

export ABACUS_STERNHEIMER_FE_GW=1
export ABACUS_STERNHEIMER_FE_ELEMENTS=3
export ABACUS_STERNHEIMER_FE_ORDER=4
export ABACUS_STERNHEIMER_FE_QUAD=5
export ABACUS_STERNHEIMER_FE_TOL=1e-5
export ABACUS_STERNHEIMER_FE_MAX_ITER=500
export ABACUS_STERNHEIMER_FE_GW_NS=16
export ABACUS_STERNHEIMER_FE_GW_NBANDS=40
export ABACUS_STERNHEIMER_FE_GW_K_INDICES="0,1,2,3,4,9,10,11,12,13,14,15,18,19,20,21,22,27,28,29,36,83,84,85,92,93,94,101,166"
export ABACUS_STERNHEIMER_FE_GW_TFGRID="/HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/tfgrid.txt"
export ABACUS_STERNHEIMER_FE_GW_WC_DIR="/HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/wc_raw_w_dst_e3_clean"
export ABACUS_STERNHEIMER_FE_GW_OUT_DIR="/HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/fegw_dst_clean/ZnO_cln_e3_ns16/out"

cd "/HPC/ghj/fe_gw_ibx_ssh/cases/ZnO_k888/fegw_dst_clean/ZnO_cln_e3_ns16"
echo "START $(date) host=$(hostname) FE_E=3 NS=16 CLEAN_VFULL"
mpirun -n 1 "/HPC/ghj/abacus-master-ghj/build/abacus_std_para" > run.log 2>&1
echo "DONE $(date)"

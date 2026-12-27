#!/bin/bash
#SBATCH -J mnf2_qsgw_hse06
#SBATCH -p normal
#SBATCH -N 4
#SBATCH --ntasks-per-node=4
#SBATCH --cpus-per-task=7
#SBATCH --gres=dcu:4
#SBATCH --mem=100G
#SBATCH --time=24:00:00
#SBATCH -o <REDACTED_CLUSTER_PATH>

set -euo pipefail
source /etc/profile.d/modules.sh
module purge
module load compiler/cmake/3.24.1 compiler/devtoolset/11.2.1 mpi/hpcx/2.13.1/gcc-11.2.1 compiler/rocm/dtk/25.04.3 mathlib/fftw/3.3.8/double/gnu
export MKLROOT=<REDACTED_SOFTWARE_PATH>
export LD_LIBRARY_PATH="<REDACTED_CLUSTER_PATH>"

unset LIBRPA_DIAG_STOP_AFTER_TAU0
export OMP_NUM_THREADS=7
export MKL_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export OMP_PLACES=cores
export OMP_PROC_BIND=close
export OMP_MAX_ACTIVE_LEVELS=1
export OMP_DYNAMIC=FALSE
export MALLOC_ARENA_MAX=4
export MALLOC_TRIM_THRESHOLD_=1048576
export MALLOC_MMAP_THRESHOLD_=1048576
export LIBRI_CHI0_LAYOUT=original
export LIBRI_EXX_LAYOUT=original
export LIBGDLA_PERIODIC_GW_PAIR=1
export LIBGDLA_PERIODIC_GW_COMPACT=1

export OMPI_MCA_pml=^ucx
export OMPI_MCA_osc=^ucx
export OMPI_MCA_btl=self,vader,tcp
export OMPI_MCA_btl_tcp_if_include=ib0
export OMPI_MCA_coll_hcoll_enable=0
export OMPI_MCA_coll_ucc_enable=0

cd "<REDACTED_CLUSTER_PATH>"
ulimit -s unlimited
ulimit -c 0
time -p mpirun -np 16 --map-by ppr:4:node --rank-by node --bind-to none   ./run_rank.sh "<REDACTED_CLUSTER_PATH>"

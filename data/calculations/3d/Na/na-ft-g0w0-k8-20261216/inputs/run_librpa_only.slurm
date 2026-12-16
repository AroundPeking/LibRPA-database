#!/bin/bash
#SBATCH -J na8_dcu_gw
#SBATCH -p normal
#SBATCH -N 1
#SBATCH --ntasks=4
#SBATCH --ntasks-per-node=4
#SBATCH --cpus-per-task=7
#SBATCH --gres=dcu:4
#SBATCH --mem=100G
#SBATCH -t 08:00:00
#SBATCH -o <REDACTED_WORKDIR>%j.out
#SBATCH -e <REDACTED_WORKDIR>%j.err

set -euo pipefail
DIR="<REDACTED_WORKDIR>"
LIBRPA_BIN=<REDACTED_WORKDIR>

source /etc/profile.d/modules.sh 2>/dev/null || true
module purge 2>/dev/null || true
module load compiler/devtoolset/11.2.1 mpi/hpcx/2.13.1/gcc-11.2.1 compiler/rocm/dtk/25.04.3

export MKLROOT=<REDACTED_PUBLIC_PATH>
export ROCM_PATH=<REDACTED_PUBLIC_PATH>
DDLA_LIB=<REDACTED_WORKDIR>
export LD_LIBRARY_PATH="$DDLA_LIB:$ROCM_PATH/llvm/lib:$ROCM_PATH/lib:$MKLROOT/lib/intel64:${LD_LIBRARY_PATH:-}"
export OMPI_MCA_pml=^ucx OMPI_MCA_osc=^ucx OMPI_MCA_btl=self,vader,tcp OMPI_MCA_coll_hcoll_enable=0 OMPI_MCA_coll_ucc_enable=0 NCCL_SOCKET_IFNAME=ib0
export OMP_NUM_THREADS=7
export MKL_NUM_THREADS=1
ulimit -c 0
export OMP_PLACES=cores OMP_PROC_BIND=close OMP_MAX_ACTIVE_LEVELS=1 OMP_DYNAMIC=FALSE
export LIBRI_CHI0_LAYOUT=original LIBRI_EXX_LAYOUT=original

cd "$DIR"
date
hostname
/usr/bin/time -p mpirun -np 4 --map-by ppr:4:node --rank-by node --bind-to none "$LIBRPA_BIN" > librpa.log 2>&1
date
echo "=== DONE ==="

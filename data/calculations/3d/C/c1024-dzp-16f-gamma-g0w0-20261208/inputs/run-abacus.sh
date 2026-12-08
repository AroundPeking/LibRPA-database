#!/bin/bash
#SBATCH -p normal
##SBATCH --nodelist gpu007
#SBATCH -J abacus
##SBATCH -A xgren
#SBATCH --nodes=16
#SBATCH --gres=dcu:0
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=30
#SBATCH --output=./log_abacus
#SBATCH --error=./err_abacus

module purge

# module load compiler/devtoolset/9.3.1
# module load mpi/hpcx/2.13.1/gcc-9.3.1-wangxh
# export PATH=/public/software/mpi/hpcx/wangxh/devtoolset-9.3.1/hpcx-v2.13.1-gcc-MLNX_OFED_LINUX-5-redhat7-cuda11-gdrcopy2-nccl2.12-x86_64/ucx/bin:$PATH
# export LIBRARY_PATH=/public/software/mpi/hpcx/wangxh/devtoolset-9.3.1/hpcx-v2.13.1-gcc-MLNX_OFED_LINUX-5-redhat7-cuda11-gdrcopy2-nccl2.12-x86_64/ucx/lib:$LIBRARY_PATH
# export LD_LIBRARY_PATH=/public/software/mpi/hpcx/wangxh/devtoolset-9.3.1/hpcx-v2.13.1-gcc-MLNX_OFED_LINUX-5-redhat7-cuda11-gdrcopy2-nccl2.12-x86_64/ucx/lib:$LIBRARY_PATH

module load compiler/devtoolset/11.2.1
module load mpi/hpcx/2.13.1/gcc-11.2.1-wangxh
module load compiler/cmake/3.24.1

TOOL=[redacted-path]
INSTALL_DIR=$TOOL/install
SETUP_DIR=$TOOL/build

source $SETUP_DIR/setup_openblas_extern
source $SETUP_DIR/setup_scalapack_extern
source $SETUP_DIR/setup_cereal_extern
source $SETUP_DIR/setup_libxc_extern
source $SETUP_DIR/setup_fftw_extern

LIBRPA_DIR=[redacted-path]
export CPATH=$LIBRPA_DIR/include:$CPATH
export LD_LIBRARY_PATH=$LIBRPA_DIR/lib:$LIBRPA_DIR/lib64:$LD_LIBRARY_PATH
export LIBRARY_PATH=$LIBRPA_DIR/lib:$LIBRPA_DIR/lib64:$LIBRARY_PATH

echo "========================="
echo 'LD_LIBRARY_PATH:' $LD_LIBRARY_PATH
echo "========================="
echo 'PATH:' $PATH
echo "========================="
echo 'CPATH:' $CPATH
echo "========================="
echo 'C_INCLUDE_PATH:' $C_INCLUDE_PATH
echo "========================="
echo 'LIBRARY_PATH:' $LIBRARY_PATH
echo "========================="
echo 'CPLUS_INCLUDE_PATH:' $CPLUS_INCLUDE_PATH
echo "========================="


abacus_work=[redacted-path]
librpa_work=[redacted-path]
export OMP_NUM_THREADS=$SLURM_CPUS_PER_TASK

echo Begin Time: `date`
echo Working directory is $PWD
echo This job runs on the following nodes:
echo $SLURM_JOB_NODELIST
echo This job has allocated $SLURM_JOB_CPUS_PER_NODE cpu cores.
echo cpus per task: $SLURM_CPUS_PER_TASK, this should be OMP_NUM_THREADS: $OMP_NUM_THREADS

np=$((SLURM_NTASKS_PER_NODE * SLURM_NNODES))
echo "np: " $np

cp KPT_scf KPT
cp INPUT_scf INPUT

# mpirun -np $np $abacus_work > abacus_${np}.out

mpirun -n $np \
    --mca pml ob1 \
    --bind-to none \
    --report-bindings \
    $abacus_work > abacus_${np}.out

cp -a OUT.ABACUS/vxc_out.dat vxc_out

# OMP_NUM_THREADS=32 mpirun -np $np $librpa_work > LibRPA_${np}.out


echo End Time: `date`

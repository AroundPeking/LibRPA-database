#!/bin/bash
#SBATCH --job-name=c512-dzp-16f
#SBATCH --partition=debug,normal
#SBATCH --nodes=4
#SBATCH --ntasks-per-node=30
#SBATCH --gres=dcu:4
#SBATCH --mem=108G
#SBATCH --time=03:00:00
set -eo pipefail
run_root=${SLURM_SUBMIT_DIR:?}
source "$run_root/environment.sh" dcu
driver="$run_root/install/librpa/bin/chi0_main.exe"
ddla_prefix=[redacted-path]
cd "$run_root/run"
test "$SLURM_NNODES" = 4
test -s librpa.in
test -s "$run_root/binaries.sha256"
(cd "$run_root" && sha256sum -c binaries.sha256)
scontrol -o show job "$SLURM_JOBID" > allocation.txt
mpicc -O2 "$run_root/collective.c" -o ./collective
source "$run_root/site-ucx.sh"
unset OMPI_MCA_plm OMPI_MCA_btl
unset GDLA_DENSE_CHI0_AUDIT GDLA_MPI_CHI0_DENSE GDLA_MPI_DENSE_PAIR LD_PRELOAD
export CWCG_RANKS_PER_NODE=4 OMP_NUM_THREADS=7 OPENBLAS_NUM_THREADS=7 GOTO_NUM_THREADS=7
export OMP_DYNAMIC=FALSE OMP_MAX_ACTIVE_LEVELS=1
export LD_LIBRARY_PATH="$run_root/install/librpa/lib:$run_root/install/gdla/lib:$ddla_prefix/lib:$(dirname "$blas"):$LD_LIBRARY_PATH"
ldd "$driver" > linked.txt
grep -F "$run_root/install/librpa/lib/librpa.so" linked.txt
grep -F "$run_root/install/gdla/lib/libgdla.so" linked.txt
grep -F "$ddla_prefix/lib/libddla.so" linked.txt
grep -F 'librccl.so' linked.txt
if grep -q 'not found' linked.txt; then exit 2; fi
srun --mpi=none -N4 -n4 --ntasks-per-node=1 -c28 --cpu-bind=cores python3 "$run_root/place.py" select
srun --mpi=none -N4 -n4 --ntasks-per-node=1 -c1 --cpu-bind=none grep -H ACTIVE /sys/class/infiniband/mlx5_0/ports/1/state
launch=(mpirun -np 16 --map-by ppr:4:node --rank-by slot --bind-to none python3 "$run_root/rank.py")
timeout 180s "${launch[@]}" "$PWD/collective" > smoke.out 2>&1
grep -Fx '16-rank placement and MPI collective passed' smoke.out
python3 "$run_root/validate.py" --placement
mkdir -p smoke-placement
mv memory/rank-*.json smoke-placement/
( srun --overlap --mpi=none -N4 -n4 --ntasks-per-node=1 -c1 --cpu-bind=none \
    python3 "$run_root/sample-sweep.py" "$PWD" 4 dcu ) > sampler.out 2>&1 &
sampler=$!
trap 'touch sampler.stop; wait "$sampler" || true' EXIT
status=0
"${launch[@]}" "$driver" > driver.out 2>&1 || status=$?
printf '%s\n' "$status" > application-exit.txt
touch sampler.stop
sampler_status=0
wait "$sampler" || sampler_status=$?
trap - EXIT
printf '%s\n' "$sampler_status" > sampler-exit.txt
if (( status != 0 )); then tail -65 driver.out; exit "$status"; fi
python3 "$run_root/validate.py" > result.json
cat result.json

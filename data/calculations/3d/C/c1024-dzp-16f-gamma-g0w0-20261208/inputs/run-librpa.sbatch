#!/bin/bash
#SBATCH --job-name=c1024-dzp-16f
#SBATCH --partition=debug,normal
#SBATCH --nodes=16
#SBATCH --ntasks-per-node=30
#SBATCH --gres=dcu:4
#SBATCH --mem=108G
#SBATCH --time=08:00:00
set -eo pipefail
task_dir=${SLURM_SUBMIT_DIR:?}
frozen_stack=[redacted-path]
source "$task_dir/environment.sh" dcu
driver="$frozen_stack/install/librpa/bin/chi0_main.exe"
ddla_prefix=[redacted-path]
cd "$task_dir/run"
test "$SLURM_NNODES" = 16
test -s librpa.in
grep -Fx 'nfreq = 16' librpa.in
(cd "$frozen_stack" && sha256sum -c "$task_dir/c512-build.sha256")
scontrol -o show job "$SLURM_JOBID" > allocation.txt
mpicc -O2 "$task_dir/collective.c" -o ./collective
source "$task_dir/site-ucx.sh"
unset OMPI_MCA_plm OMPI_MCA_btl
unset GDLA_DENSE_CHI0_AUDIT GDLA_MPI_CHI0_DENSE GDLA_MPI_DENSE_PAIR GDLA_DENSE22_PANEL GDLA_DENSE22_X LD_PRELOAD
export CWCG_RANKS_PER_NODE=4 OMP_NUM_THREADS=7 OPENBLAS_NUM_THREADS=7 GOTO_NUM_THREADS=7
export OMP_DYNAMIC=FALSE OMP_MAX_ACTIVE_LEVELS=1
export LD_LIBRARY_PATH="$frozen_stack/install/librpa/lib:$frozen_stack/install/gdla/lib:$ddla_prefix/lib:$(dirname "$blas"):$LD_LIBRARY_PATH"
ldd "$driver" > linked.txt
grep -F "$frozen_stack/install/librpa/lib/librpa.so" linked.txt
grep -F "$frozen_stack/install/gdla/lib/libgdla.so" linked.txt
grep -F "$ddla_prefix/lib/libddla.so" linked.txt
grep -F 'librccl.so' linked.txt
if grep -q 'not found' linked.txt; then exit 2; fi
srun --mpi=none -N16 -n16 --ntasks-per-node=1 -c28 --cpu-bind=cores python3 "$task_dir/place.py" select
srun --mpi=none -N16 -n16 --ntasks-per-node=1 -c1 --cpu-bind=none grep -H ACTIVE /sys/class/infiniband/mlx5_0/ports/1/state
launch=(mpirun -np 64 --map-by ppr:4:node --rank-by slot --bind-to none python3 "$task_dir/rank.py")
timeout 240s "${launch[@]}" "$PWD/collective" > smoke.out 2>&1
grep -Fx '64-rank placement and MPI collective passed' smoke.out
python3 "$task_dir/validate.py" --placement
mkdir smoke-placement resources
mv memory/rank-*.json smoke-placement/
srun --overlap --exact --mpi=none -N16 -n16 --ntasks-per-node=1 -c1 --cpu-bind=none \
    bash "$task_dir/monitor-node.sh" "$task_dir" > sampler.out 2>&1 &
sampler=$!
trap 'touch sampler.stop; wait "$sampler" || true' EXIT
ready=0
shopt -s nullglob
for attempt in {1..60}; do
    raw=(memory/*.jsonl)
    resource=(resources/resource-*.csv)
    if (( ${#raw[@]} == 16 && ${#resource[@]} == 16 )); then ready=1; break; fi
    kill -0 "$sampler"
    sleep 1
done
test "$ready" = 1
status=0
"${launch[@]}" "$driver" > driver.out 2>&1 || status=$?
printf '%s\n' "$status" > application-exit.txt
touch sampler.stop
sampler_status=0
wait "$sampler" || sampler_status=$?
trap - EXIT
printf '%s\n' "$sampler_status" > sampler-exit.txt
if (( status != 0 )); then tail -65 driver.out; exit "$status"; fi
python3 "$task_dir/validate.py" > result.json.tmp
mv result.json.tmp result.json
cat result.json

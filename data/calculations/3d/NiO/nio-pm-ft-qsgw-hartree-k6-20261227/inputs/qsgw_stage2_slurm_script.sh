#!/bin/bash
#SBATCH -J NiO-PM6-QSGW-res
#SBATCH -p normal,debug
#SBATCH -N 1
#SBATCH -n 4
#SBATCH -c 7
#SBATCH --gres=dcu:4
#SBATCH --mem=105G
#SBATCH --time=06:00:00
#SBATCH --exclude=dcu-node,dcu-node
#SBATCH --no-requeue
#SBATCH -o qsgw-res-%j.log
set -eo pipefail
umask 077
ulimit -c 0
ulimit -s unlimited
cd "$SLURM_SUBMIT_DIR"
stage=$PWD
sha256sum -c qsgw.sha256
source_job=$1
build_job=$2
check_job=$3
mode=$4
prev_job=$5
[[ "$source_job" =~ ^[0-9]+$ && "$build_job" =~ ^[0-9]+$ && "$check_job" =~ ^[0-9]+$ && "$prev_job" =~ ^[0-9]+$ ]]
[[ "$mode" == "hartree" || "$mode" == "fixed" ]]
in_file="qsgw-${mode}.in"
test -s "$in_file"
ab="$stage/pbe-$source_job"
root="$stage/build-$build_job"
checks="$stage/check-$check_job"
prev_dir="$stage/qsgw-${mode}-$prev_job"
prev_ckpt="$prev_dir/librpa.d/qsgw_checkpoint.bin"
test -s "$ab/complete"
test -s "$root/linked"
test -s "$checks/complete"
test -s "$prev_ckpt"
test "$(cat "$checks/build.id")" = "$build_job"
cmp "$root/binaries.sha256" "$checks/binaries.sha256"
test "$(echo "$SLURM_JOB_GPUS" | awk -F, '{ print NF }')" = 4
grep -qx 'use_gpu = true' "$in_file"
grep -qxE 'parallel_routing = (libri|libgdla)' "$in_file"
grep -qx 'task = qsgw' "$in_file"
base="$HOME/ai-runs/qsgw-soc-stages-r1"
(cd "$root"; sha256sum -c binaries.sha256; sha256sum -c greenx.sha256)
echo "fc450e3f17c90a8d3070316f872b7ac1378fc5ce40b3528567ef71e0d4a59644  $base/env.sh" | sha256sum -c -
source "$base/env.sh"
export LD_LIBRARY_PATH="$root/prefix/rpa/lib:$root/prefix/gdla/lib:$root/prefix/ddla/lib:$LD_LIBRARY_PATH"
export OMPI_MCA_coll_hcoll_enable=0 OMPI_MCA_coll_ucc_enable=0 OMPI_MCA_plm_slurm_args=--overlap
export OMPI_MCA_pml=ob1 OMPI_MCA_btl=self,vader PMIX_MCA_gds=hash
export NCCL_DEBUG=WARN NCCL_SOCKET_IFNAME=ib0
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_MAIN_FREE=1
export OMP_NUM_THREADS=7 OPENBLAS_NUM_THREADS=1 OMP_DYNAMIC=FALSE OMP_STACKSIZE=80M
exe=$root/prefix/rpa/bin/chi0_main.exe
out="$stage/qsgw-${mode}-res-$SLURM_JOBID"
mkdir -p "$out/librpa.d"
hostname | tee "$out/node"
date -Is | tee "$out/started"
echo "$mode" > "$out/mode"
echo "$prev_job" > "$out/resumed_from"
sha256sum "$prev_ckpt" > "$out/restart.sha256"
cp "$0" "$out/launch.sbatch"
cp "$stage"/{qsgw.sha256,stage.py} "$out/"
cp "$stage/$in_file" "$out/qsgw.in"
cp "$ab"/{data.sha256,abacus.sha256,density.sha256} "$out/"
cp "$root"/{source.id,gdla.id,binaries.sha256,thirdparty.sha256} "$out/"
ldd "$exe" > "$out/libraries.txt"
for lib in rpa gdla ddla; do grep -F "=> $root/prefix/$lib/lib/lib$lib.so" "$out/libraries.txt"; done
if grep -F 'not found' "$out/libraries.txt"; then exit 14; fi
env | grep -E '^(HIP_VISIBLE_DEVICES|ROCR_VISIBLE_DEVICES|CUDA_VISIBLE_DEVICES|SLURM_(JOB_ID|NTASKS|JOB_GPUS|CPUS_PER_TASK)|OMP_NUM_THREADS|OPENBLAS_NUM_THREADS)=' > "$out/allocation.txt"
test "$SLURM_NTASKS" = 4
work=$(mktemp -d /HPC/tmp${mode}-res-$SLURM_JOBID-XXXXXXXX)
mkdir -p "$work/librpa.d"
echo "$work" > "$out/scratch"
df -h "$work" "$stage"
test "$(df -B1 --output=avail "$work" | tail -1)" -gt 18000000000
cd "$work"
tar xzf "$stage/qsgw-inputs.tar.gz"
sha256sum -c --quiet bundle.sha256
tar xzf "$ab/abacus.tar.gz"
sha256sum --quiet -c "$out/data.sha256"
sha256sum -c "$out/density.sha256"
cmp inputs.sha256 bundle/inputs.sha256
"$APPY" -Bu bundle/stage.py | tee "$out/stage.log"
cp OUT.librpa/{band_kpath_info,thermal_occupation_v1.dat,band_out.txt,bz_sampling_out,basis_aux_out,basis_aux_shrink_out,basis_wfc_out} "$out/"
cp stage.json "$out/"
test "$(head -1 OUT.librpa/band_kpath_info | xargs)" = "40 40 1 136"
sha256sum OUT.librpa/band_*txt > "$out/path.sha256"
cp "$prev_ckpt" "$work/restart_checkpoint.bin"
sed -e "s|^qsgw_restart_file = .*|qsgw_restart_file = $work/restart_checkpoint.bin|" \
    -e "s|^qsgw_max_iter = .*|qsgw_max_iter = 20|" \
    "$out/qsgw.in" > librpa.in
cat >> librpa.in <<EOF
input_dir = $work/OUT.librpa/
output_dir = $work/librpa.d/
qsgw_checkpoint_file = $work/librpa.d/qsgw_checkpoint.bin
EOF
cp librpa.in "$out/librpa.in.resolved"
monitor=''
cleanup() {
    if test -n "$monitor"; then kill "$monitor" 2>/dev/null || true; fi
    rm -rf "$work" || true
}
trap cleanup EXIT
(while true; do
    {
        date -Is
        if [ -f "$work/librpa.d/qsgw_iterations.dat" ]; then
            echo "--- qsgw_iterations.dat ---"
            cat "$work/librpa.d/qsgw_iterations.dat"
        fi
        if [ -f "$work/run.log" ]; then
            echo "--- progress ---"
            grep -E "QSGW restored|Hamiltonian symmetry projection|QSGW Pulay/DIIS|QSGW iteration [0-9]+:|QSGW converged|QSGW reached|accepted=1|Time for Wc computation" "$work/run.log" | tail -n 20 || true
            echo "--- tail ---"
            tail -n 5 "$work/run.log" || true
        fi
    } > "$out/live-progress.txt.tmp" 2>/dev/null && mv -f "$out/live-progress.txt.tmp" "$out/live-progress.txt" 2>/dev/null || true
    sleep 30
done) &
monitor=$!
date -Is | tee "$out/mpi-started"
rc=0
/usr/bin/time -v -o "$work/time.txt" mpirun --bind-to none -np 4 "$exe" > "$work/run.log" 2> "$work/err" || rc=$?
date -Is | tee "$out/mpi-finished"
echo "$rc" > "$out/returncode"
cp "$work/run.log" "$out/run.log" || true
cp "$work/err" "$out/err" || true
cp "$work/time.txt" "$out/time.txt" || true
ls -lh "$work/librpa.d" > "$out/output-list.txt" || true
# Copy compact & final outputs back from node-local SSD to /public
for f in qsgw_iterations.dat qsgw_eigenvalues.dat qsgw_qp.csv qsgw_hartree.csv qsgw_checkpoint.bin; do
    [ -f "$work/librpa.d/$f" ] && cp "$work/librpa.d/$f" "$out/librpa.d/"
done
cp "$work/librpa.d"/*_band_spin_*.dat "$out/librpa.d/" 2>/dev/null || true
cp "$work/librpa.d"/energy_qp_* "$out/librpa.d/" 2>/dev/null || true
last_csr=$(ls -1 "$work/librpa.d"/hrs1_nao_qsgw_iter_*.csr 2>/dev/null | sort | tail -n 1 || true)
[ -n "$last_csr" ] && cp "$last_csr" "$out/librpa.d/"
if ((rc != 0)); then
    tail -30 "$out/run.log" | cut -c1-200
    tail -15 "$out/err" | cut -c1-200
    exit "$rc"
fi
grep -i 'librpa finished successfully' "$out/run.log"
for pat in 'Lib(RI|GDLA).*chi0 backend=(GPU|HIP)' 'Lib(RI|GDLA).*EXX' 'Thermal Lib(RI|GDLA).*CWCG backend=(GPU|HIP)' 'QSGW completed iterations:'; do
    grep -E "$pat" "$out/run.log" | tail -1
done
test -s "$out/librpa.d/qsgw_iterations.dat"
test -s "$out/librpa.d/qsgw_eigenvalues.dat"
ls "$out/librpa.d"/QSGW_band_spin_1_*.dat >/dev/null
ls "$out/librpa.d"/GW_band_spin_1_*.dat >/dev/null
if [[ "$mode" == "hartree" ]]; then
    test -s "$out/librpa.d/qsgw_hartree.csv"
    sha_extra=(qsgw_hartree.csv)
else
    sha_extra=()
fi
cd "$out/librpa.d"
sha256sum qsgw_iterations.dat qsgw_eigenvalues.dat *_band_spin_*.dat energy_qp_* qsgw_checkpoint.bin "${sha_extra[@]}" > "$out/results.sha256"
date -Is > "$out/complete"

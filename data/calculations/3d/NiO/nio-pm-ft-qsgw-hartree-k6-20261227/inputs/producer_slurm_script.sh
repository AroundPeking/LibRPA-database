#!/bin/bash
#SBATCH -p normal,debug
#SBATCH -J NiO-PM6-AB
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 26
#SBATCH --gres=dcu:0
#SBATCH --mem=105G
#SBATCH --time=02:30:00
#SBATCH --exclude=dcu-node,dcu-node
#SBATCH --no-requeue
#SBATCH -o producer-%j.log
set -eo pipefail
umask 077
ulimit -s unlimited
ulimit -c 0
trap 'echo "failed at line $LINENO" >&2; date -Is' ERR

cd "$SLURM_SUBMIT_DIR"
stage="$PWD"
test "$(id -un)" = hpcuser
sha256sum -c producer.sha256

out="$stage/pbe-$SLURM_JOBID"
mkdir -p "$out"
cp "$0" "$out/launch.sbatch"

# Verified personal master@e5c45827c ABACUS binary (abacus-preflight recorded)
ab_dir="/HPC/ai-runs/mos2-perf-mem-20261224-r1/ab-perf-p3-23973988"
abenv="/HPC/ai-runs/qsgw-k666-otf-r1/build-23944031/ab-env.sh"
exe="$ab_dir/abacus"
hash="ed3ad76145ee6e3868c85fbb18bbb0acac952fa5993053c140e7cff61b593133"
echo "$hash  $exe" | sha256sum -c -
echo "c3dbaaf67f5a8ef46984bdab3910a8dedd39e50278fafa8915ded9e2c3db1dce  $abenv" | sha256sum -c -
source "$abenv"
iomp="$MKLROOT/../compiler/lib/intel64_lin/libiomp5.so"
test -s "$iomp"
LD_PRELOAD="$iomp" ldd "$exe" > "$out/libraries.txt"
if grep -F "not found" "$out/libraries.txt"; then exit 18; fi

export OMP_NUM_THREADS=$SLURM_CPUS_PER_TASK MKL_NUM_THREADS=1 OMP_DYNAMIC=FALSE OMP_STACKSIZE=192M OMP_MAX_ACTIVE_LEVELS=1
export I_MPI_PIN=0 I_MPI_HYDRA_BOOTSTRAP=fork I_MPI_FABRICS=shm KMP_AFFINITY=disabled KMP_BLOCKTIME=0 OMP_WAIT_POLICY=PASSIVE

date -Is; hostname; grep Cpus_allowed_list /proc/self/status
work=$(mktemp -d /HPC/tmp$SLURM_JOBID-XXXXXXXX)
echo "$work" > "$out/scratch"
trap 'rm -rf "$work"' EXIT

df -h "$work" "$stage"
test "$(df -B1 --output=avail "$work" | tail -1)" -gt 16000000000
cd "$work"
tar xzf "$stage/inputs.tar.gz"
sha256sum -c --quiet inputs.sha256
mkdir -p mesh/OUT.librpa hartree/OUT.librpa

for s in scf band mesh hartree; do
    echo "=== Begin $s $(date -Is) ==="
    echo "$hash  $exe" | sha256sum -c -
    mkdir -p "$out/$s"
    rc=0
    (cd "$s"; /usr/bin/time -v -o "$out/$s/time.txt" env LD_PRELOAD="$iomp" "$exe" > "$out/$s/run.log" 2> "$out/$s/err") || rc=$?
    for f in "$s"/OUT.NiO*/{KPT.info,INPUT,warning.log,running_*.log,eig_occ.txt,*otf*.abfs}; do
        if test -s "$f"; then cp "$f" "$out/$s/"; fi
    done
    if ((rc != 0)); then
        tail -25 "$out/$s/run.log" || true
        tail -15 "$out/$s/err" || true
        exit "$rc"
    fi
    grep -E 'TOTAL +Time' "$out/$s/run.log" || tail -6 "$out/$s/run.log"
    if test "$s" = scf; then
        grep -Ei 'SCF IS CONVERGED|convergence has been achieved' scf/OUT.NiO/running_scf.log "$out/scf/run.log"
        sha256sum scf/OUT.NiO/chg.cube > "$out/density.sha256"
    fi
    sha256sum -c "$out/density.sha256"
done

date -Is
test -s mesh/OUT.librpa/band_out.txt
test -s mesh/OUT.NiO/hrs1_nao.csr
test -s mesh/OUT.NiO/rr.csr
test -s mesh/OUT.NiO/vxck16_nao.txt
test -s band/OUT.NiO_band/vxck136_nao.txt
test -s band/OUT.NiO_band/wfk136_nao.txt
test -s hartree/OUT.librpa/v1_coulomb_hartree_iq_1_rank0.dat
test -s hartree/OUT.librpa/v1_Cs_hartree_shrinked_data_0.txt
test -s mesh/OUT.librpa/basis_aux_shrink_out
cmp mesh/OUT.librpa/basis_aux_out hartree/OUT.librpa/basis_aux_out
cmp mesh/OUT.librpa/basis_aux_shrink_out hartree/OUT.librpa/basis_aux_shrink_out
cmp mesh/OUT.librpa/basis_wfc_out hartree/OUT.librpa/basis_wfc_out

echo "=== Aux & shrink aux basis match PASSED ==="
head -4 mesh/OUT.librpa/basis_aux_out
head -4 mesh/OUT.librpa/basis_aux_shrink_out
head -6 mesh/OUT.librpa/band_out.txt
head -2 mesh/OUT.librpa/bz_sampling_out

du -sh */OUT.*
find mesh/OUT.librpa -maxdepth 1 -type f -printf '%f %s\n' | sort > "$out/ri-files.txt"
find hartree/OUT.librpa -maxdepth 1 -type f -printf '%f %s\n' | sort > "$out/hartree-ri-files.txt"
find mesh/OUT.NiO band/OUT.NiO_band -maxdepth 1 -type f -printf '%p %s\n' | sort > "$out/out-files.txt"

shopt -s nullglob
files=(
    mesh/OUT.librpa/*
    hartree/OUT.librpa/basis_aux_out
    hartree/OUT.librpa/basis_aux_shrink_out
    hartree/OUT.librpa/basis_wfc_out
    hartree/OUT.librpa/v1_coulomb_hartree_iq_*
    hartree/OUT.librpa/v1_Cs_hartree_shrinked_data_*
    mesh/OUT.NiO/{*.csr,vxck*_nao.txt,vxc_out.dat,eig_occ.txt,KPT.info}
    band/OUT.NiO_band/{vxck*_nao.txt,vxc_out.dat,wfk*_nao.txt,eig_occ.txt,KPT.info}
    scf/OUT.NiO/chg.cube
    inputs.sha256
)
find "${files[@]}" -type f -print0 | sort -z | xargs -0 sha256sum > "$out/data.sha256"
tar cf - "${files[@]}" | gzip -1 > abacus.tar.gz
size=$(stat -c %s abacus.tar.gz)
echo "compressed_bytes=$size"
test "$(df -B1 --output=avail "$stage" | tail -1)" -gt "$((size + 2000000000))"
cp abacus.tar.gz "$out/"
sha256sum abacus.tar.gz > "$out/abacus.sha256"
cd "$out"
sha256sum -c abacus.sha256
date -Is > complete
cat complete

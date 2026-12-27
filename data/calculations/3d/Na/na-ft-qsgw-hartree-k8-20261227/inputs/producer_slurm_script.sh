#!/bin/bash
#SBATCH -p normal,debug
#SBATCH -J Na8-QSGW-PBE
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 26
#SBATCH --gres=dcu:0
#SBATCH --mem=105G
#SBATCH --time=02:45:00
#SBATCH --exclude=dcu-node,dcu-node
#SBATCH --no-requeue
#SBATCH -o producer-%j.log
set -eo pipefail
umask 077
ulimit -s unlimited
ulimit -c 0
cd "$SLURM_SUBMIT_DIR"
stage=$PWD
sha256sum -c producer.sha256
out=$stage/pbe-$SLURM_JOBID
mkdir "$out"
cp "$0" "$out/launch.sbatch"
build=$HOME/ai-runs/qsgw-k666-otf-r1/build-23944031
cd "$build"
echo "10fa1d372593287c484e6cffb5543aa4d19a21ef61dc3341d42b82187af8b4ee  manifest.sha256" | sha256sum -c -
sha256sum --quiet -c manifest.sha256
cp manifest.sha256 snapshot.sha256 sources.sha256 thirdparty.sha256 ab-env.sh CMakeCache.txt "$out/"
source "$build/ab-env.sh"
exe=$build/abacus
hash=c8924b60846c29182a38c9187dd34cf3bcb80a535448057575ce6b12cd920cd7
echo "$hash  $exe" | sha256sum -c -
iomp="$MKLROOT/../compiler/lib/intel64_lin/libiomp5.so"
test -s "$iomp"
LD_PRELOAD="$iomp" ldd "$exe" > "$out/libraries.txt"
if grep -F "not found" "$out/libraries.txt"; then exit 18; fi
export OMP_NUM_THREADS=$SLURM_CPUS_PER_TASK MKL_NUM_THREADS=1 OMP_DYNAMIC=FALSE OMP_STACKSIZE=192M OMP_MAX_ACTIVE_LEVELS=1
export I_MPI_PIN=0 I_MPI_HYDRA_BOOTSTRAP=fork I_MPI_FABRICS=shm KMP_AFFINITY=disabled KMP_BLOCKTIME=0 OMP_WAIT_POLICY=PASSIVE
date -Is; hostname; grep Cpus_allowed_list /proc/self/status
work=$(mktemp -d /HPC/tmp$SLURM_JOBID-XXXXXXXX)
echo "$work" > "$out/scratch"
df -h "$work" "$stage"
test "$(df -B1 --output=avail "$work" | tail -1)" -gt 16000000000
cd "$work"
tar xzf "$stage/inputs.tar.gz"
sha256sum -c --quiet inputs.sha256
mkdir mesh/OUT.librpa
for s in scf band mesh; do
   echo "Begin $s $(date -Is)"
   echo "$hash  $exe" | sha256sum -c -
   mkdir "$out/$s"
   rc=0
   (cd "$s"; /usr/bin/time -v -o "$out/$s/time.txt" env LD_PRELOAD="$iomp" "$exe" > "$out/$s/run.log" 2> "$out/$s/err") || rc=$?
   for f in "$s"/OUT.Na*/{KPT.info,INPUT,warning.log,running_*.log,eig_occ.txt,*otf*.abfs}; do
      if test -s "$f";then cp "$f" "$out/$s/";fi
   done
   if ((rc!=0));then tail -16 "$out/$s/run.log"; tail -6 "$out/$s/err"; exit "$rc";fi
   grep -E 'TOTAL +Time' "$out/$s/run.log"
   if test "$s" = scf;then
      grep -Ei 'SCF IS CONVERGED|convergence has been achieved' scf/OUT.Na/running_scf.log "$out/scf/run.log"
      sha256sum scf/OUT.Na/chg.cube >"$out/density.sha256"
   fi
   sha256sum -c "$out/density.sha256"
done
date -Is
test -s mesh/OUT.librpa/band_out.txt
test -s mesh/OUT.Na/hrs1_nao.csr
test -s mesh/OUT.Na/rr.csr
test -s mesh/OUT.Na/vxck29_nao.txt
test -s band/OUT.Na_band/vxck101_nao.txt
test -s band/OUT.Na_band/wfk101_nao.txt
du -sh */OUT.*
find mesh/OUT.librpa -maxdepth 1 -type f -printf '%f %s\n' | sort > "$out/ri-files.txt"
find mesh/OUT.Na band/OUT.Na_band -maxdepth 1 -type f -printf '%p %s\n' | sort > "$out/out-files.txt"
head -6 mesh/OUT.librpa/band_out.txt
head -2 mesh/OUT.librpa/bz_sampling_out
shopt -s nullglob
files=(
  mesh/OUT.librpa/*
  mesh/OUT.Na/{*.csr,vxck*_nao.txt,vxc_out.dat,eig_occ.txt,KPT.info}
  band/OUT.Na_band/{vxck*_nao.txt,vxc_out.dat,wfk*_nao.txt,eig_occ.txt,KPT.info}
  scf/OUT.Na/chg.cube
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
rm -rf "$work"
date -Is > complete
cat complete

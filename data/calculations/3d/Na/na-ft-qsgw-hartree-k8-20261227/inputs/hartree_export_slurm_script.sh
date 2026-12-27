#!/bin/bash
#SBATCH -p normal,debug
#SBATCH -J Na8-H-ab
#SBATCH -N 1
#SBATCH -n 1
#SBATCH -c 26
#SBATCH --gres=dcu:0
#SBATCH --mem=105G
#SBATCH --time=01:30:00
#SBATCH --exclude=dcu-node,dcu-node
#SBATCH --no-requeue
#SBATCH -o hartree-ab-%j.log
set -eo pipefail
umask 077
ulimit -s unlimited
ulimit -c 0
trap 'echo "failed at line $LINENO" >&2; date -Is' ERR

cd "$SLURM_SUBMIT_DIR"
stage="$PWD"
test "$(id -un)" = hpcuser
ab="$stage/pbe-23953754"
test -s "$ab/complete"
test -s "$ab/abacus.tar.gz"
test -s "$stage/inputs.tar.gz"

out="$stage/hartree-$SLURM_JOBID"
mkdir -p "$out"
cp "$0" "$out/launch.sbatch"

# Verified personal master@e5c45827c ABACUS binary (same as NiO pbe-24015761, preflight-verified 2026-12-27)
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

cd "$work"
tar xzf "$stage/inputs.tar.gz"
sha256sum -c --quiet inputs.sha256
tar xzf "$ab/abacus.tar.gz" scf/OUT.Na/chg.cube mesh/OUT.librpa/basis_aux_out mesh/OUT.librpa/basis_aux_shrink_out mesh/OUT.librpa/basis_wfc_out
sha256sum -c "$ab/density.sha256"

mkdir -p hartree/OUT.librpa
cp mesh/{STRU,KPT,Na.upf,Na_qztp.orb} hartree/
cat > hartree/INPUT <<'EOF'
INPUT_PARAMETERS
suffix          Na_hartree
ntype           1
latname         user_defined_lattice
basis_type      lcao
dft_functional  pbe
nspin           1
lspinorb        0
nbands          42
ecutwfc         100
ks_solver       scalapack_gvx
pseudo_dir      ./
orbital_dir     ./
nelec_delta     0
smearing_method fd
smearing_sigma  0.0019000869380733278
scf_thr         1e-10
scf_nmax        200
mixing_type     broyden
mixing_beta     0.2
calculation     nscf
symmetry        -1
init_chg        file
read_file_dir   ../scf/OUT.Na/
rpa             1
rpa_cal_exx     0
rpa_outdir      ./OUT.librpa
out_librpa_reader_version 1
out_librpa_hartree 1
exx_singularity_correction massidda
exx_ewald_dimension 3
exx_separate_loop 1
exx_pca_threshold 10
shrink_abfs_pca_thr 1e-4
shrink_lu_inv_thr 1e-3
exx_cs_inv_thr 1e-5
exx_rotate_abfs 1
exx_ewald_tail_check enlarge
exx_ccp_rmesh_times 5
rpa_ccp_rmesh_times 5
exx_real_number 1
exx_abfs_mode   otf_2c_lri
exx_otf_eps_cut 1e-5
exx_otf_out_abfs 1
gamma_only 0
kpar 1
out_ndigits 16
EOF
cp hartree/INPUT "$out/INPUT_hartree"

echo "=== Begin hartree export $(date -Is) ==="
rc=0
(cd hartree; /usr/bin/time -v -o "$out/time.txt" env LD_PRELOAD="$iomp" "$exe" > "$out/run.log" 2> "$out/err") || rc=$?
for f in hartree/OUT.Na_hartree/{KPT.info,INPUT,warning.log,running_*.log,eig_occ.txt,*otf*.abfs}; do
    if test -s "$f"; then cp "$f" "$out/"; fi
done
if ((rc != 0)); then
    tail -25 "$out/run.log" || true
    tail -15 "$out/err" || true
    exit "$rc"
fi
grep -E 'TOTAL +Time' "$out/run.log" || tail -6 "$out/run.log"
sha256sum -c "$ab/density.sha256"

test -s hartree/OUT.librpa/v1_coulomb_hartree_iq_1_rank0.dat
test -s hartree/OUT.librpa/v1_Cs_hartree_shrinked_data_0.txt
cmp mesh/OUT.librpa/basis_aux_out hartree/OUT.librpa/basis_aux_out
cmp mesh/OUT.librpa/basis_aux_shrink_out hartree/OUT.librpa/basis_aux_shrink_out
cmp mesh/OUT.librpa/basis_wfc_out hartree/OUT.librpa/basis_wfc_out
echo "=== Exact basis_aux_out / basis_aux_shrink_out / basis_wfc_out match PASSED ==="
if [ -f "$ab/mesh/Na_otf_2clri.abfs" ] && [ -f "$out/Na_otf_2clri.abfs" ]; then
    sha256sum "$ab/mesh/Na_otf_2clri.abfs" "$out/Na_otf_2clri.abfs" | tee "$out/abfs_compare.sha256"
fi

shopt -s nullglob
files=(
    hartree/OUT.librpa/basis_aux_out
    hartree/OUT.librpa/basis_aux_shrink_out
    hartree/OUT.librpa/basis_wfc_out
    hartree/OUT.librpa/v1_coulomb_hartree_iq_*
    hartree/OUT.librpa/v1_Cs_hartree_shrinked_data_*
)
find "${files[@]}" -type f -print0 | sort -z | xargs -0 sha256sum > "$out/data.sha256"
tar cf - "${files[@]}" | gzip -1 > hartree-export.tar.gz
cp hartree-export.tar.gz "$out/"
sha256sum "$out/hartree-export.tar.gz" > "$out/hartree.sha256"
ls -lh "$out/hartree-export.tar.gz"
date -Is > "$out/complete"
cat "$out/complete"

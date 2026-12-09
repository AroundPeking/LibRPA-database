#!/bin/bash
#SBATCH --job-name=mgo-sk-tau1e-3
#SBATCH --partition=regular
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=56
#SBATCH --mem=0
#SBATCH --exclusive
#SBATCH --time=06:00:00
#SBATCH --output=/HPC/ghj/mgo_lindep_cure_20261206/MgO_sk_tau1e-3/gw-%j.out
#SBATCH --error=/HPC/ghj/mgo_lindep_cure_20261206/MgO_sk_tau1e-3/gw-%j.err

set -euo pipefail
unset LIBRPA_DIAG_STOP_AFTER_TAU0

cd "/HPC/ghj/mgo_lindep_cure_20261206/MgO_sk_tau1e-3/gw"
rm -f GW_band_spin_*.dat KS_band_spin_*.dat EXX_band_spin_*.dat energy_qp librpa_para_* run.out run.err
source /HPC/minyez/mgo/software/env_librpa.sh
export OMP_NUM_THREADS=56 MKL_NUM_THREADS=1 MKL_DYNAMIC=TRUE OMP_DYNAMIC=FALSE OMP_MAX_ACTIVE_LEVELS=1 OMP_PLACES=cores OMP_PROC_BIND=close
ulimit -s unlimited

"$OMPI_ROOT/bin/mpirun" -np 1 --map-by slot:PE=56 --bind-to core "/HPC/minyez/mgo/software/build_intel_openmpi/chi0_main.head_star_fix_20261202.exe" > run.out 2> run.err

grep -q "libRPA finished successfully" run.out
test -s GW_band_spin_1.dat
echo "GW_SK_tau1e-3_DONE"

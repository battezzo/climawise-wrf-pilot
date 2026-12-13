#!/usr/bin/env bash
set -euo pipefail
root=${CW_ROOT:-/srv/climawise-wrf}
shared=${CW_SHARED:-/mnt/f/CLIMAWISE_WRF_2.5KM}
wrf="${CW_INSTALL_ROOT:-$root}/WRF-4.7.1"
mode=${1:-full}
if [[ ! "$mode" =~ ^(full|short|benchmark)$ ]]; then echo "Modo WRF inválido." >&2; exit 2; fi
start=${CW_START:-2026-11-27_09:00:00}
end=${CW_END:-2026-11-28_00:00:00}
[[ "$mode" != short ]] || end=$(date -u -d "${start/_/ } UTC +3 hours" +%Y-%m-%d_%H:%M:%S)
ranks=${CW_MPI_RANKS:-4}
mkdir -p "$root/run-$mode" "$root/logs"
cd "$root/run-$mode"
for file in "$wrf"/run/*; do
 [[ -f "$file" && "$(basename "$file")" != namelist.input ]] && ln -sfn "$file" . || true
done
for file in "$root"/preprocess-full/met_em.d01.*.nc; do ln -sfn "$file" .; done
if [[ "$mode" == full || "$mode" == benchmark ]]; then
  cache=${CW_THOMPSON_CACHE:-$root/run-short}
  for table in "$cache"/{qr_acr_qg_V4.dat,qr_acr_qsV2.dat,freezeH2O.dat}; do
    [[ ! -s "$table" || -e "$(basename "$table")" ]] || cp "$table" ./
  done
fi
dim=$(python3 -c 'import glob,netCDF4 as n; d=n.Dataset(sorted(glob.glob("met_em*"))[0]); print(len(d.dimensions["num_metgrid_levels"]), d.getncattr("NUM_METGRID_SOIL_LEVELS"))')
read -r met soil <<<"$dim"
configure=(python3 -B "$shared/SCRIPTS/configure_domain.py" --domain "${CW_DOMAIN:-oeste-pr-2500m}" --output "$PWD" --start "$start" --end "$end" --metlevels "$met" --soillevels "$soil" --step "${WRF_TIME_STEP:-12}" --mpi-ranks "$ranks")
"${configure[@]}"
export OMP_NUM_THREADS=1 OMPI_ALLOW_RUN_AS_ROOT=1 OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1
/usr/bin/time -v mpirun --use-hwthread-cpus --bind-to hwthread -np "$ranks" ./real.exe >"$root/logs/real-$mode.log" 2>&1
grep -q 'SUCCESS COMPLETE REAL_EM INIT' rsl.out.0000
cp rsl.out.0000 "$root/logs/real-rsl-$mode.log"
test -s wrfinput_d01; test -s wrfbdy_d01
if [[ "$mode" == benchmark ]]; then
  "${configure[@]}" --benchmark-minutes "${2:-2}"
fi
/usr/bin/time -v mpirun --use-hwthread-cpus --bind-to hwthread -np "$ranks" ./wrf.exe >"$root/logs/wrf-$mode.log" 2>&1
grep -q 'SUCCESS COMPLETE WRF' rsl.out.0000
if [[ "$mode" == full && -n ${CW_THOMPSON_CACHE:-} ]]; then
  mkdir -p "$CW_THOMPSON_CACHE"
  for table in qr_acr_qg_V4.dat qr_acr_qsV2.dat freezeH2O.dat; do
    if [[ -s "$table" && ! -s "$CW_THOMPSON_CACHE/$table" ]]; then
      cp "$table" "$CW_THOMPSON_CACHE/.$table.tmp"
      mv -T -- "$CW_THOMPSON_CACHE/.$table.tmp" "$CW_THOMPSON_CACHE/$table"
    fi
  done
fi
if [[ "$mode" == full ]]; then
 if [[ -n "${CW_RESULTS:-}" ]]; then
  mkdir -p "$CW_RESULTS"/{OUTPUT,LOGS,CONFIG}
  for file in wrfout_d01_*; do cp "$file" "$CW_RESULTS/OUTPUT/${file//:/-}.nc"; done
  cp namelist.input "$root/preprocess-full/namelist.wps" "$CW_RESULTS/CONFIG/"
  cp "$root"/logs/*.log "$CW_RESULTS/LOGS/"
  exit 0
 fi
 mkdir -p "$shared/OUTPUT" "$shared/LOGS" "$shared/CONFIG"
 for file in wrfout_d01_*; do cp "$file" "$shared/OUTPUT/${file//:/-}.nc"; done
 cp namelist.input "$shared/CONFIG/"
 cp "$root/preprocess-full/namelist.wps" "$shared/CONFIG/"
 cp "$root"/logs/*.log "$shared/LOGS/"
fi

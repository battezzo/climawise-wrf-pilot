#!/usr/bin/env bash
set -euo pipefail
root=${CW_ROOT:-/srv/climawise-wrf}
shared=${CW_SHARED:-/mnt/f/CLIMAWISE_WRF_2.5KM}
wps="${CW_INSTALL_ROOT:-$root}/WPS-4.7.0"
mode=${1:-full}
domain=${CW_DOMAIN:-oeste-pr-2500m}
mkdir -p "$root/logs" "$root/preprocess-$mode"
cd "$root/preprocess-$mode"
start=${CW_START:-2026-11-27_09:00:00}
end=${CW_END:-2026-11-28_00:00:00}
inputs=("$root"/icon/ICON_*.grib2)
if [[ "$mode" == first ]]; then end=$start; inputs=("$root/icon/ICON_003.grib2"); fi
geo="$root/geog"
geo_dir=$(python3 -B "$shared/SCRIPTS/wrf_domains.py" "$domain" geography_directory)
if [[ ! -s "$shared/GEOG/$geo_dir/ready.txt" ]]; then
  echo "O recorte geográfico oficial ainda está em preparação." >&2
  exit 6
fi
mkdir -p "$geo" "$root/geog-extra"
if [[ ! -s "$root/geog-extra/orogwd_10m/con/index" ]]; then
  tar -xf "$shared/GEOG/orogwd_10m.tar.bz2" -C "$root/geog-extra"
fi
for dataset in "$shared/GEOG/$geo_dir"/*/; do
  name=$(basename "$dataset")
  if [[ "$domain" == sul-sudeste-3km && "$name" =~ ^soiltype_(top|bot)_30s$ ]]; then
    # WPS already ignores category 0 outside 1–16. Mark it missing in the
    # per-run index to avoid issuing a warning for every such source pixel.
    mkdir -p "$geo/$name"
    if grep -q '^missing_value[[:space:]]*=' "$dataset/index"; then
      cp "$dataset/index" "$geo/$name/index"
    else
      { cat "$dataset/index"; printf '\nmissing_value=0\n'; } >"$geo/$name/index"
    fi
    for tile in "$dataset"/[0-9]*; do ln -sfn "$tile" "$geo/$name/$(basename "$tile")"; done
  else
    ln -sfn "${dataset%/}" "$geo/$name"
  fi
done
ln -sfn "$root/geog-extra/orogwd_10m" "$geo/orogwd_10m"
python3 -B "$shared/SCRIPTS/configure_domain.py" --domain "$domain" --output "$PWD" --start "$start" --end "$end" --geog "$geo"
ln -sfn "$wps/geogrid" geogrid
ln -sfn "$wps/metgrid" metgrid
ln -sfn "$shared/CONFIG/Vtable.ICON-Global" Vtable
"$wps/link_grib.csh" "${inputs[@]}"
/usr/bin/time -v "$wps/ungrib.exe" >"$root/logs/ungrib-$mode.log" 2>&1
grep -q 'Successful completion' "$root/logs/ungrib-$mode.log"
if [[ ! -s geo_em.d01.nc ]]; then
  /usr/bin/time -v "$wps/geogrid.exe" >"$root/logs/geogrid-$mode.log" 2>&1
  [[ -s geo_em.d01.nc ]] || { cat "$root/logs/geogrid-$mode.log" >&2; exit 7; }
fi
/usr/bin/time -v "$wps/metgrid.exe" >"$root/logs/metgrid-$mode.log" 2>&1
grep -q 'Successful completion' "$root/logs/metgrid-$mode.log"
test -s "met_em.d01.${start}.nc"

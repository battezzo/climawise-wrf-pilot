#!/usr/bin/env bash
set -euo pipefail

scripts=$(cd -- "$(dirname -- "$0")" && pwd)
export CW_SHARED=${CW_SHARED:-$(dirname -- "$scripts")}
export CW_INSTALL_ROOT=${CW_INSTALL_ROOT:-/srv/climawise-wrf}
export CW_DOMAIN=${CW_DOMAIN:-oeste-pr-2500m}
publish_root=${CW_PUBLISH_ROOT:-"$CW_SHARED/DAILY"}
cycle=${1:-$(date -u +%Y%m%d)06}
forecast_hours=${CW_FORECAST_HOURS:-15}
if [[ ! "$forecast_hours" =~ ^(3|6|12|15)$ ]]; then echo "Selecione 3, 6, 12 ou 15 horas de previsão." >&2; exit 2; fi
first_lead=${CW_ICON_START_LEAD:-3}
[[ $first_lead =~ ^(3|9)$ ]] || { echo "O primeiro prazo ICON deve ser +3 ou +9 h." >&2; exit 2; }
leads=()
for ((lead=first_lead; lead<=first_lead+forecast_hours; lead+=3)); do leads+=("$lead"); done
[[ $cycle =~ ^[0-9]{8}(00|06|12|18)$ ]] || { echo "Use uma rodada AAAAMMDDHH (UTC)." >&2; exit 2; }
cycle_date="${cycle:0:8} ${cycle:8:2}:00 UTC"
icon_run=$(date -u -d "$cycle_date" +%Y-%m-%dT%H:%M:%S+00:00)
CW_START=$(date -u -d "$cycle_date +${leads[0]} hours" +%Y-%m-%d_%H:%M:%S)
CW_END=$(date -u -d "$cycle_date +${leads[-1]} hours" +%Y-%m-%d_%H:%M:%S)
export CW_START CW_END
spacing=$(python3 -B "$scripts/wrf_domains.py" "$CW_DOMAIN" spacing)
geo_dir=$(python3 -B "$scripts/wrf_domains.py" "$CW_DOMAIN" geography_directory)
if [[ $CW_DOMAIN != oeste-pr-2500m ]]; then publish_root="$publish_root/$CW_DOMAIN"; fi
if [[ $forecast_hours != 15 ]]; then publish_root="$publish_root/${forecast_hours}h"; fi
printf 'ICON: %s\nWRF %s m (%s): %s a %s UTC\nDestino: %s/%s\n' "$icon_run" "$spacing" "$CW_DOMAIN" "$CW_START" "$CW_END" "$publish_root" "$cycle"
if [[ ${2:-} == --dry-run ]]; then exit 0; fi

final="$publish_root/$cycle"
mkdir -p "$CW_INSTALL_ROOT/runs" "$publish_root"
exec 9>"$CW_INSTALL_ROOT/wrf-daily.lock"
flock -n 9 || { echo "Já existe uma rodada WRF em execução." >&2; exit 1; }

if [[ ! -f "$final/manifest.json" ]]; then
    CW_ROOT=$(mktemp -d "$CW_INSTALL_ROOT/runs/$cycle.XXXXXX")
    CW_RESULTS=$(mktemp -d "$publish_root/.$cycle.XXXXXX")
    export CW_ROOT CW_RESULTS
    mkdir -p "$CW_ROOT"/{tmp,matplotlib}
    export TMPDIR="$CW_ROOT/tmp" MPLCONFIGDIR="$CW_ROOT/matplotlib"
    export OPENBLAS_NUM_THREADS=1
    trap 'echo "Rodada interrompida. Diagnóstico em $CW_ROOT"' ERR
    if [[ ${CW_REUSE_COMPILED:-0} == 1 ]]; then
        for binary in WRF-4.7.1/run/real.exe WRF-4.7.1/run/wrf.exe WPS-4.7.0/geogrid.exe WPS-4.7.0/ungrib.exe WPS-4.7.0/metgrid.exe; do
            test -x "$CW_INSTALL_ROOT/$binary" || { echo "Executável existente indisponível: $binary" >&2; exit 4; }
        done
    else
        bash "$scripts/install_wrf.sh" "$CW_INSTALL_ROOT" "$CW_SHARED"
    fi
    if [[ ! -s "$CW_SHARED/GEOG/$geo_dir/ready.txt" ]]; then
        python3 -Bu "$scripts/extract_geog.py" --domain "$CW_DOMAIN"
    fi
    if [[ -n ${CW_ICON_ARCHIVE:-} ]]; then
        icon_source="$CW_ICON_ARCHIVE/$cycle"
        test -s "$icon_source/manifest.json" || { echo "Arquivo ICON ausente para $cycle." >&2; exit 6; }
        python3 -B -c 'import json,sys; assert json.load(open(sys.argv[1]))["run"] == sys.argv[2], "Ciclo incompatível com o arquivo"' "$icon_source/manifest.json" "$cycle"
    else
        python3 -Bu "$scripts/download_icon.py" --run "$cycle" --output "$CW_ROOT/icon-raw" --leads "${leads[@]}"
        icon_source="$CW_ROOT/icon-raw/$cycle"
    fi
    python3 -Bu "$scripts/prepare_icon.py" "$icon_source" "$CW_ROOT/icon" --domain "$CW_DOMAIN" --hours "${leads[@]}"
    bash "$scripts/run_wps.sh" full
    bash "$scripts/run_wrf.sh" full

    PYTHONPATH="$scripts" python3 -B - "$icon_run" <<'PY'
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from netCDF4 import Dataset
import numpy as np
from plot_reflectivity import plot, wrf_time
from wrf_domains import DOMAINS

root = Path(os.environ['CW_RESULTS'])
shared = Path(os.environ['CW_SHARED'])
icon = datetime.fromisoformat(sys.argv[1])
domain_id = os.environ['CW_DOMAIN']
spacing = DOMAINS[domain_id].spacing
start, end = (wrf_time(os.environ[name]) for name in ('CW_START', 'CW_END'))
expected = {start + timedelta(hours=n) for n in range(int((end-start).total_seconds()/3600)+1)}
files = sorted((root/'OUTPUT').glob('wrfout_d01_*.nc'))
if len(files) != len(expected):
    raise ValueError(f'Esperados {len(expected)} NetCDF, produzidos {len(files)}.')
frames = []
for file in files:
    with Dataset(file) as nc:
        if len(nc.dimensions['Time']) != 1:
            raise ValueError(f'Quadro incompleto: {file.name}')
        valid = wrf_time(nc.variables['Times'][0].tobytes().decode())
        if valid not in expected or wrf_time(nc.getncattr('SIMULATION_START_DATE')) != start:
            raise ValueError(f'Horário inesperado: {file.name}')
        if float(nc.DX) != spacing or float(nc.DY) != spacing:
            raise ValueError(f'Resolução inesperada: {file.name}')
        refl = np.ma.masked_invalid(nc.variables['REFL_10CM'][0])
        if not refl.count():
            raise ValueError(f'Quadro sem refletividade válida: {file.name}')
        maximum = float(refl.max())
    expected.remove(valid)
    if os.environ.get('CW_SINGLE_FRAME') == '1' and valid != end:
        continue
    image = plot(file, shared, icon, root/'IMAGENS', domain_id)
    frames.append({'validUtc': valid.isoformat(), 'image': 'IMAGENS/'+image.name, 'maxDbz': maximum})

if expected or not frames or (os.environ.get('CW_SINGLE_FRAME') == '1' and len(frames) != 1):
    raise ValueError('Rodada incompleta ou quantidade de cartas inesperada.')
manifest = {'source': 'WRF ClimaWise / ICON Global DWD', 'gridMeters': spacing, 'domain': domain_id,
            'iconRunUtc': icon.isoformat(), 'wrfStartUtc': start.isoformat(), 'wrfEndUtc': end.isoformat(), 'frames': frames}
(root/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
PY
    mv -T -- "$CW_RESULTS" "$final"
    trap - ERR
fi

latest="$publish_root/latest.json"
if [[ ! -f "$latest" ]] || [[ $cycle > $(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["cycle"])' "$latest") ]]; then
    pending=$(mktemp "$publish_root/.latest.XXXXXX")
    printf '{"cycle":"%s","manifest":"%s/manifest.json"}\n' "$cycle" "$cycle" > "$pending"
    mv -T -- "$pending" "$latest"
fi

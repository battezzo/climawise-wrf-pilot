#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
mkdir -p WRF WPS GEOG
download() {
    local url=$1 output=$2
    [[ ! -s "$output" ]] || return 0
    curl --fail --location --retry 4 --retry-all-errors --connect-timeout 20 \
        --silent --show-error "$url" --output "$output.part"
    mv -- "$output.part" "$output"
}

root=${CW_INSTALL_ROOT:-/srv/climawise-wrf}
if [[ ! -x "$root/WRF-4.7.1/main/wrf.exe" || ! -x "$root/WPS-4.7.0/metgrid.exe" ]]; then
    download https://codeload.github.com/wrf-model/WRF/tar.gz/refs/tags/v4.7.1 WRF/WRF-v4.7.1.tar.gz
    download https://codeload.github.com/wrf-model/WPS/tar.gz/refs/tags/v4.7.0 WPS/WPS-v4.7.0.tar.gz
    download https://codeload.github.com/NCAR/noahmp/tar.gz/e5c0859874407859936739e8be8741f9aed369ee WRF/NoahMP-e5c0859.tar.gz
    download https://codeload.github.com/NCAR/MYNN-EDMF/tar.gz/90f36c25259ec1960b24325f5b29ac7c5adeac73 WRF/MYNN-EDMF-90f36c2.tar.gz
fi

geo=$(python3 -B SCRIPTS/wrf_domains.py "${CW_DOMAIN:-oeste-pr-2500m}" geography_directory)
if [[ ! -s "GEOG/$geo/ready.txt" ]]; then
    download https://www2.mmm.ucar.edu/wrf/src/wps_files/geog_high_res_mandatory.tar.gz GEOG/geog_high_res_mandatory.tar.gz
    test "$(stat -c %s GEOG/geog_high_res_mandatory.tar.gz)" -eq 2772782816
fi
download https://www2.mmm.ucar.edu/wrf/src/wps_files/orogwd_10m.tar.bz2 GEOG/orogwd_10m.tar.bz2

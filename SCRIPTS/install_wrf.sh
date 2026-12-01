#!/usr/bin/env bash
set -euo pipefail
root=${1:-/srv/climawise-wrf}
shared=${2:-/mnt/f/CLIMAWISE_WRF_2.5KM}
export NETCDF="$root/netcdf" WRFIO_NCD_LARGE_FILE_SUPPORT=1
mkdir -p "$root"/{logs,tmp,netcdf}
ln -sfn /usr/include "$NETCDF/include"
ln -sfn /usr/lib/x86_64-linux-gnu "$NETCDF/lib"
ln -sfn /usr/bin "$NETCDF/bin"
test -s "$NETCDF/lib/libnetcdff.so"
export TMPDIR="$root/tmp"
cd "$root"
test -d WRF-4.7.1 || tar -xzf "$shared/WRF/WRF-v4.7.1.tar.gz"
test -d WPS-4.7.0 || tar -xzf "$shared/WPS/WPS-v4.7.0.tar.gz"
cd "$root/WRF-4.7.1"
for item in 'noahmp:NoahMP-e5c0859' 'MYNN-EDMF:MYNN-EDMF-90f36c2'; do
 dir="phys/${item%%:*}"
 archive="${item#*:}"
 if [[ ! -s "$dir/.climawise-pin" ]]; then
   mkdir -p "$dir"
   tar -xzf "$shared/WRF/$archive.tar.gz" -C "$dir" --strip-components=1
   printf '%s\n' "$archive" > "$dir/.climawise-pin"
 fi
done
if [[ ! -s main/wrf.exe || ! -s main/real.exe ]]; then
 # Verified GNU dmpar option for WRF 4.7.1 on Linux x86_64.
 wrf_choice=${WRF_GNU_DMPAR_OPTION:-34}
 printf '%s\n1\n' "$wrf_choice" | ./configure >"$root/logs/wrf-configure.log" 2>&1
 grep -Eq "^DM_FC.*mpi" configure.wrf
 /usr/bin/time -v ./compile -j "${WRF_BUILD_JOBS:-4}" em_real >"$root/logs/wrf-compile.log" 2>&1
fi
for name in main/wrf.exe main/real.exe; do
 test -s "$name" || { echo "Executável WRF ausente: $name" >&2; exit 4; }
done
export WRF_DIR="$root/WRF-4.7.1"
cd "$root/WPS-4.7.0"
if [[ ! -s geogrid.exe || ! -s ungrib.exe || ! -s metgrid.exe ]]; then
 wps_choice=${WPS_GNU_SERIAL_OPTION:-1}
 printf '%s\n' "$wps_choice" | ./configure --build-grib2-libs >"$root/logs/wps-configure.log" 2>&1
 grep -Eq "^SFC.*gfortran" configure.wps
 /usr/bin/time -v ./compile >"$root/logs/wps-compile.log" 2>&1
fi
for name in geogrid.exe ungrib.exe metgrid.exe; do
 test -s "$name" || { echo "Executável WPS ausente: $name" >&2; exit 5; }
done
for p in geogrid.exe metgrid.exe ungrib.exe "$WRF_DIR/main/wrf.exe" "$WRF_DIR/main/real.exe"; do
 file "$p"; dependencies=$(ldd "$p"); if grep -q 'not found' <<<"$dependencies"; then exit 5; fi
done

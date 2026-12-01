#!/usr/bin/env bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get -o Dpkg::Options::=--force-unsafe-io install -y --no-install-recommends ca-certificates curl git build-essential gfortran perl m4 cmake  openmpi-bin libopenmpi-dev libnetcdf-dev libnetcdff-dev netcdf-bin libhdf5-dev tcsh file  zlib1g-dev libpng-dev libeccodes-dev libeccodes-tools cdo time  python3 python3-eccodes python3-numpy python3-scipy python3-netcdf4 python3-matplotlib python3-cartopy python3-pyproj python3-xarray
gcc --version | head -1
gfortran --version | head -1
nc-config --version
nf-config --version
mpif90 --showme

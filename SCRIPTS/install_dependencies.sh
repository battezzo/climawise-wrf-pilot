#!/usr/bin/env bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt_options=(-o Acquire::Retries=2 -o Acquire::https::Timeout=20 -o Acquire::http::Timeout=20)
apt-get "${apt_options[@]}" update
apt-get "${apt_options[@]}" -o Dpkg::Options::=--force-unsafe-io install -y --no-install-recommends \
    ca-certificates curl git build-essential gfortran perl m4 cmake \
    openmpi-bin libopenmpi-dev libnetcdf-dev libnetcdff-dev netcdf-bin libhdf5-dev \
    tcsh file zlib1g-dev libpng-dev time python3 python3-eccodes python3-numpy \
    python3-scipy python3-netcdf4 python3-matplotlib python3-cartopy
gcc --version | head -1
gfortran --version | head -1
nc-config --version
nf-config --version
mpif90 --showme

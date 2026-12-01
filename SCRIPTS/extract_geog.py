#!/usr/bin/env python3
from pathlib import Path, PurePosixPath
import argparse
import gzip
import re
import shutil
import tarfile
from wrf_domains import DOMAINS, DEFAULT_DOMAIN

BASE = Path(__file__).resolve().parents[1] / 'GEOG'
ARCHIVE = BASE / 'geog_high_res_mandatory.tar.gz'
TILE = re.compile(r'^(\d+)-(\d+)\.(\d+)-(\d+)$')

def safe(path):
    p = PurePosixPath(path)
    return p if len(p.parts) >= 3 and p.parts[0] == 'WPS_GEOG' and all(part not in ('.', '..') and not part.startswith('.') for part in p.parts) else None

def parse_index(blob):
    result = {}
    for line in blob.decode('utf-8',errors='replace').splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            key, value = line.split('=',1)
            result[key.strip()] = value.strip().split('#')[0].strip().strip('"')
    return result

def bounds(index, tile, extent):
    west, east, south, north = extent
    if index.get('projection') not in ('regular_ll', 'regular_latlon'):
        return True
    try:
        a,b,c,d = (int(num) for num in tile.groups())
        x,y,lat,lon,dx,dy = (float(index[name]) for name in ('known_x','known_y','known_lat','known_lon','dx','dy'))
        xs = sorted(lon + (i-x)*dx for i in (a,b))
        ys = sorted(lat + (i-y)*dy for i in (c,d))
        return ys[0] <= north and ys[1] >= south and any(
            xs[0]+shift <= east and xs[1]+shift >= west for shift in (-360,0,360))
    except (ValueError, KeyError):
        return True

def main(domain):
    out = BASE / domain.geography_directory
    indices = {}
    with gzip.open(ARCHIVE,'rb') as compressed, tarfile.open(fileobj=compressed,mode='r|',bufsize=4*1024*1024) as arc:
        for info in arc:
            p=safe(info.name)
            if p and info.isfile() and p.name=='index':
                indices['/'.join(p.parts[1:-1])]=parse_index(arc.extractfile(info).read())
    if not indices:
        raise ValueError('Pacote sem índices geográficos WPS')
    print(f"{len(indices)} índices oficiais identificados",flush=True)
    totals = {}
    with gzip.open(ARCHIVE,'rb') as compressed, tarfile.open(fileobj=compressed,mode='r|',bufsize=4*1024*1024) as arc:
        for info in arc:
            p=safe(info.name)
            if not p or not info.isfile(): continue
            dataset='/'.join(p.parts[1:-1])
            match=TILE.fullmatch(p.name)
            if match and not bounds(indices.get(dataset,{}),match,domain.geography_bounds): continue
            target=out/dataset/p.name
            target.parent.mkdir(parents=True,exist_ok=True)
            existing=BASE.joinpath(*p.parts)
            if not target.is_file() or target.stat().st_size!=info.size:
                if existing.is_file() and existing.stat().st_size==info.size:
                    shutil.copyfile(existing,target)
                else:
                    temp=target.with_suffix('.part')
                    with arc.extractfile(info) as source,temp.open('wb') as output:
                        shutil.copyfileobj(source,output,1024*1024)
                    if temp.stat().st_size!=info.size:raise IOError(info.name)
                    temp.replace(target)
            if match: totals[dataset]=totals.get(dataset,0)+1
    for key in sorted(indices):
        if not (out/key/'index').is_file() or not totals.get(key):raise ValueError(f'Conjunto regional incompleto: {key}')
        print(key,totals[key],flush=True)
    (out/'ready.txt').write_text('Pacote WPS regional validado\n',encoding='utf-8')
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--domain',choices=DOMAINS,default=DEFAULT_DOMAIN)
    main(DOMAINS[parser.parse_args().domain])

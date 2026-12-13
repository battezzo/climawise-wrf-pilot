#!/usr/bin/env python3
from pathlib import Path
from datetime import datetime, timedelta
from hashlib import file_digest
import argparse
import bz2
import json

import eccodes as ec
import numpy as np
from scipy.spatial import cKDTree
from wrf_domains import DOMAINS, DEFAULT_DOMAIN

STEP = .125

def coordinate(values, unit):
    if unit in ('rad','radian'):
        return np.degrees(values)
    if unit.lower() not in ('degree', 'degrees', 'degree n', 'degree e', 'deg', 'degrees_north','degrees_east'):
        raise ValueError(f'Unidade da grade desconhecida: {unit}')
    return values

def cartesian(lat,lon):
    lat,lon=np.radians(lat),np.radians(lon)
    return np.stack((np.cos(lat)*np.cos(lon),np.cos(lat)*np.sin(lon),np.sin(lat)),axis=-1)

def decode(path, expected_sha):
    with path.open('rb') as fp:
        if file_digest(fp,'sha256').hexdigest()!=expected_sha: raise ValueError(f'Hash inválido: {path}')
    payload=path.read_bytes()
    buf=bz2.decompress(payload) if payload.startswith(b'BZh') else payload
    if buf[:4]!=b'GRIB' or buf[7]!=2 or buf[-4:]!=b'7777' or int.from_bytes(buf[8:16],'big')!=len(buf):
        raise ValueError(f'GRIB2 incompleto: {path}')
    return ec.codes_new_from_message(buf)

def signature(gid):
    if ec.codes_get(gid,'gridDefinitionTemplateNumber')!=101:
        raise ValueError('Grade ICON inesperada')
    return ec.codes_get(gid,'uuidOfHGrid'), ec.codes_get(gid,'numberOfDataPoints')

def main(args):
    WEST, EAST, SOUTH, NORTH = DOMAINS[args.domain].icon_bounds
    manifest=json.loads((args.source/'manifest.json').read_text())
    entries=manifest['files']
    coords={}
    grid=None
    for row in entries:
        if row['field'] not in ('clat','clon'): continue
        gid=decode(args.source/row['name'],row['sha256'])
        try:
            key=signature(gid)
            if grid and grid!=key: raise ValueError('Grades diferentes para CLAT/CLON')
            grid=key
            coords[row['field']]=coordinate(ec.codes_get_values(gid),ec.codes_get(gid,'units'))
        finally: ec.codes_release(gid)
    lon=(coords['clon']+180)%360-180
    lat=coords['clat']
    region=np.flatnonzero((lat>=SOUTH-1)&(lat<=NORTH+1)&(lon>=WEST-1)&(lon<=EAST+1))
    regular_lon=np.arange(WEST,EAST+STEP/2,STEP)
    regular_lat=np.arange(SOUTH,NORTH+STEP/2,STEP)
    xx,yy=np.meshgrid(regular_lon,regular_lat)
    distance,index=cKDTree(cartesian(lat[region],lon[region])).query(cartesian(yy.ravel(),xx.ravel()))
    if np.max(distance)*6371>22: raise ValueError('Distância de remapeamento ICON acima de 22 km')
    index=region[index]
    run=datetime.strptime(manifest['run'],'%Y%m%d%H')
    args.output.mkdir(parents=True,exist_ok=True)
    hours = args.hours or manifest['hours']
    if not set(hours).issubset(manifest['hours']):
        raise ValueError('Horas fora do manifesto')
    for hour in hours:
        out=args.output/f'ICON_{hour:03d}.grib2'
        temp=out.with_suffix('.tmp')
        with temp.open('wb') as fp:
            for row in entries:
                if row['field'] in ('clat','clon') or (row['hour'] is not None and row['hour']!=hour): continue
                gid=decode(args.source/row['name'],row['sha256'])
                try:
                    get=lambda key:ec.codes_get(gid,key)
                    if signature(gid)!=grid: raise ValueError(f'UUID de grade divergente: {row["name"]}')
                    if get('dataDate')!=int(run.strftime('%Y%m%d')) or get('dataTime')!=run.hour*100:
                        raise ValueError(f'Rodada divergente: {row["name"]}')
                    valid=run+timedelta(hours=hour)
                    if row['hour'] is not None and (get('validityDate'),get('validityTime'))!=(int(valid.strftime('%Y%m%d')),valid.hour*100):
                        raise ValueError(f'Validade divergente: {row["name"]}')
                    values=ec.codes_get_values(gid)[index]
                    if not np.isfinite(values).all() or get('bitmapPresent') and np.any(values==get('missingValue')):
                        raise ValueError(f'Campo obrigatório possui ausência regional: {row["name"]}')
                    ec.codes_set(gid,'gridDefinitionTemplateNumber',0)
                    for k,v in dict(Ni=len(regular_lon),Nj=len(regular_lat),iScansNegatively=0,jScansPositively=1,
                                    jPointsAreConsecutive=0,alternativeRowScanning=0,
                                    latitudeOfFirstGridPointInDegrees=SOUTH,longitudeOfFirstGridPointInDegrees=WEST%360,
                                    latitudeOfLastGridPointInDegrees=NORTH,longitudeOfLastGridPointInDegrees=EAST%360,
                                    iDirectionIncrementInDegrees=STEP,jDirectionIncrementInDegrees=STEP).items():
                        ec.codes_set(gid,k,int(v) if k in ('Ni','Nj') else v)
                    ec.codes_set(gid,'packingType','grid_simple')
                    ec.codes_set(gid,'bitsPerValue',24)
                    # Move only invariant fields into the target forecast validity.
                    if row['hour'] is None:
                        ec.codes_set(gid,'stepUnits',1)
                        ec.codes_set(gid,'forecastTime',hour)
                    ec.codes_set_values(gid,values)
                    ec.codes_write(gid,fp)
                finally: ec.codes_release(gid)
        temp.replace(out)
        print(f'{hour:03d}: {out.name} ({out.stat().st_size:,} bytes), {len(regular_lon)} x {len(regular_lat)}',flush=True)

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('source',type=Path)
    ap.add_argument('output',type=Path)
    ap.add_argument('--hours',type=int,nargs='+')
    ap.add_argument('--domain',choices=DOMAINS,default=DEFAULT_DOMAIN)
    main(ap.parse_args())

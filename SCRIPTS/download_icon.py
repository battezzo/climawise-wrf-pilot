#!/usr/bin/env python3
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from urllib.error import HTTPError
from urllib.parse import unquote
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen
import argparse
import hashlib
import json
import re
import shutil
import time
import sys

ROOT = 'https://opendata.dwd.de/weather/nwp/v1/m/icon/p'
PRESSURE = ('t', 'u', 'v', 'relhum', 'fi')
SURFACE = ('ps', 'pmsl', 't_g', 't_2m', 'relhum_2m', 'u_10m', 'v_10m', 'w_snow', 'h_snow', 'fr_ice')
SOIL = ('t_so', 'w_so')
STATIC = ('clat', 'clon', 'fr_land', 'hsurf')

def icon_cycle(value):
    if not re.fullmatch(r'\d{10}', value):
        raise argparse.ArgumentTypeError('Use AAAAMMDDHH para a rodada ICON.')
    try:
        cycle = datetime.strptime(value, '%Y%m%d%H')
    except ValueError as error:
        raise argparse.ArgumentTypeError('Data de rodada ICON inválida.') from error
    if cycle.hour not in (0, 6, 12, 18):
        raise argparse.ArgumentTypeError('A rodada ICON deve ser 00, 06, 12 ou 18 UTC.')
    return value

def fetch(url, sink, *, validate=None):
    for retry in range(3):
        try:
            with urlopen(Request(url, headers={'User-Agent': 'ClimaWise WRF Experiment'}),timeout=35) as source:
                shutil.copyfileobj(source, sink)
            if validate is not None and not validate():
                raise ValueError(f'GRIB2 inválido ou truncado: {url}')
            return
        except (OSError, ValueError) as error:
            if isinstance(error, HTTPError) and error.code == 404:
                raise
            sink.seek(0)
            sink.truncate()
            if retry == 2:
                raise
            time.sleep(2**retry)

class IncompleteCycle(ValueError):
    """An advertised date has not yet published every required field."""


def links(url, *, missing_ok=False):
    body = BytesIO()
    try:
        fetch(url, body)
    except HTTPError as error:
        if missing_ok and error.code == 404:
            return set()
        raise
    # Only single path entries, never external URLs or parent directory paths.
    return {name for name in re.findall(r'href="([^"?/]+/?)"', body.getvalue().decode("utf-8"))
            if name not in {'./','../'} and not name.startswith('#')}


def run_directory(run):
    moment = datetime.strptime(run,"%Y%m%d%H")
    return moment.strftime("%Y-%m-%dT%H") + '%3A00'


def forecast_file(hour):
    return f'PT{hour:03d}H00M.grib2'


def level_catalog(field):
    kind = 100 if field in PRESSURE else 106
    base = f'{ROOT}/{field.upper()}/lvt1/{kind}/lv1'
    return base, sorted(entry[:-1] for entry in links(base+'/')
                        if re.fullmatch(r'[0-9]+(?:[.][0-9]+)?/',entry))


def inventory(run, hours):
    if not hours or min(hours)<0 or max(hours)>180 or len(set(hours))!=len(hours):
        raise ValueError('Informe passos distintos entre 0 e 180 horas.')
    with ThreadPoolExecutor(12) as pool:
        levels = dict(zip(PRESSURE+SOIL,pool.map(level_catalog,PRESSURE+SOIL)))
        pressure = set.intersection(*(set(levels[field][1]) for field in PRESSURE))
        common = sorted(pressure,key=int,reverse=True)
        if not {'100000','5000'}.issubset(pressure):
            raise IncompleteCycle(f'Níveis isobáricos sem cobertura suficiente: {common} Pa.')
        if any(not levels[field][1] for field in SOIL):
            raise IncompleteCycle('Sem níveis de solo no catálogo oficial da DWD.')
        queue = [(field,None,f'{ROOT}/{field.upper()}') for field in SURFACE+STATIC]
        queue += [(field,level,f'{levels[field][0]}/{level}')
                  for field in PRESSURE+SOIL
                  for level in (common if field in PRESSURE else levels[field][1])]
        cycle = run_directory(run)
        def scan(job):
            field, level, directory = job
            point = f'{directory}/r/{cycle}/s/'
            listed = links(point,missing_ok=True)
            desired = [(None,forecast_file(0))] if field in STATIC else [(hour,forecast_file(hour)) for hour in hours]
            missing = [step for step,name in desired if name not in listed]
            if missing:
                label = 'estático +000' if field in STATIC else ', '.join(f'+{h:03}' for h in missing)
                raise IncompleteCycle(f'DWD ICON {run}: {field} {level or ""} sem {label}.')
            return [(field,step,f'{field}_{run}_{("static" if step is None else f"{step:03}")}{("_"+level) if level else ""}.grib2',
                     point+name) for step,name in desired]
        fields = list(pool.map(scan,queue))
    print('Níveis comuns ICON (Pa):',common,file=sys.stderr,flush=True)
    return [entry for rows in fields for entry in rows]


def latest_ready(hours, limit=4):
    cycles = []
    for entry in links(f'{ROOT}/T_2M/r/'):
        label=unquote(entry).rstrip('/')
        try:
            stamp=datetime.strptime(label,"%Y-%m-%dT%H:%M").strftime("%Y%m%d%H")
            cycles.append(icon_cycle(stamp))
        except (ValueError,argparse.ArgumentTypeError):
            continue
    for run in sorted(set(cycles),reverse=True)[:limit]:
        try:
            inventory(run,hours)
            return run
        except IncompleteCycle as error:
            print(str(error),file=sys.stderr)
    raise IncompleteCycle('Nenhuma das rodadas recentes da DWD contém todos os passos solicitados.')


def valid_grib(path):
    with path.open('rb') as data:
        header = data.read(16)
        if len(header)!=16 or header[:4]!=b'GRIB' or header[7]!=2:
            return False
        if int.from_bytes(header[8:16],'big')!=path.stat().st_size:
            return False
        data.seek(-4,2)
        return data.read(4)==b'7777'


def download(args):
    root = args.output / args.run
    root.mkdir(parents=True, exist_ok=True)
    entries = inventory(args.run, args.leads)
    def save(entry):
        field, hour, name, url = entry
        path = root / name
        if not path.is_file() or not valid_grib(path):
            temp = path.with_suffix('.grib2.part')
            try:
                with temp.open('w+b') as out:
                    def validate_temp():
                        out.flush()
                        return valid_grib(temp)
                    fetch(url, out, validate=validate_temp)
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        return dict(field=field, hour=hour, name=name, url=url, size=path.stat().st_size, sha256=digest)
    with ThreadPoolExecutor(6) as workers:
        results = []
        for result in workers.map(save, entries):
            results.append(result)
            if len(results) % 25 == 0: print(f'{len(results)}/{len(entries)} GRIB2',flush=True)
    temp = root / 'manifest.part'
    temp.write_text(json.dumps({'run':args.run, 'hours':args.leads, 'files':results},indent=2),encoding='utf-8')
    temp.replace(root / 'manifest.json')
    print(f'{len(results)} arquivos, {sum(row["size"] for row in results)/2**30:.2f} GiB',flush=True)

if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    group=cli.add_mutually_exclusive_group(required=True)
    group.add_argument('--run',type=icon_cycle)
    group.add_argument('--latest-ready',action='store_true', help='Encontra e imprime apenas a última rodada completa UTC.')
    cli.add_argument('--leads', type=int, nargs='+', default=[3,6,9,12,15,18])
    cli.add_argument('--output', type=Path, default=Path(__file__).resolve().parents[1]/'ICON_DATA')
    cli.add_argument('--inventory',action='store_true')
    args = cli.parse_args()
    try:
        if args.latest_ready:
            print(latest_ready(args.leads))
        elif args.inventory:
            for row in inventory(args.run,args.leads):
                print(*row)
        else:
            download(args)
    except (IncompleteCycle, OSError, ValueError) as error:
        cli.exit(1, f'Falha na fonte oficial ICON: {error}\n')

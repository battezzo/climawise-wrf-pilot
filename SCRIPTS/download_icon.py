#!/usr/bin/env python3
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen
import argparse
import hashlib
import json
import re
import shutil
import time

ROOT = 'https://opendata.dwd.de/weather/nwp/icon/grib'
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

def fetch(url, sink):
    for retry in range(3):
        try:
            with urlopen(Request(url, headers={'User-Agent': 'ClimaWise WRF Experiment'}),timeout=35) as source:
                shutil.copyfileobj(source, sink)
            return
        except OSError:
            sink.seek(0)
            sink.truncate()
            if retry == 2:
                raise
            time.sleep(2**retry)

def inventory(run, hours):
    from io import BytesIO
    base = f'{ROOT}/{run[-2:]}'
    def scan(field):
        body = BytesIO()
        fetch(f'{base}/{field}/', body)
        links = set(re.findall(r'href="([^"/]+[.]grib2[.]bz2)"',body.getvalue().decode()))
        links = sorted(link for link in links if link.startswith('icon_global_icosahedral_') and f'_{run}_' in link)
        if field in STATIC:
            names = [link for link in links if f'time-invariant_{run}_' in link]
            if len(names) != 1: raise ValueError(f'{field}: campo estático ausente')
            return [(field, None, name, f'{base}/{field}/{name}') for name in names]
        flavor = 'pressure-level' if field in PRESSURE else 'soil-level' if field in SOIL else 'single-level'
        group = []
        reference = None
        for hour in hours:
            prefix = f'icon_global_icosahedral_{flavor}_{run}_{hour:03d}_'
            names = [name for name in links if name.startswith(prefix)]
            keys = {name[len(prefix):].split('_')[0] for name in names}
            if not names or (reference is not None and keys != reference):
                raise ValueError(f'{field} +{hour}: níveis ou campos ausentes')
            reference = keys
            group.extend((field, hour, name, f'{base}/{field}/{name}') for name in names)
        return group
    with ThreadPoolExecutor(6) as workers:
        fields = list(workers.map(scan, PRESSURE+SURFACE+SOIL+STATIC))
    levels = [{int(name.split('_')[-2]) for _, hour, name, _ in group if hour == hours[0]}
              for group in fields[:len(PRESSURE)]]
    common = set.intersection(*levels)
    if 1000 not in common or 50 not in common or min(common) > 50:
        raise ValueError(f'Níveis isobáricos sem cobertura suficiente: {sorted(common)}')
    print('Níveis comuns:', sorted(common), flush=True)
    return [entry for group in fields for entry in group
            if entry[0] not in PRESSURE or int(entry[2].split('_')[-2]) in common]

def download(args):
    root = args.output / args.run
    root.mkdir(parents=True, exist_ok=True)
    entries = inventory(args.run, args.leads)
    def save(entry):
        field, hour, name, url = entry
        path = root / name
        if not path.is_file():
            temp = path.with_suffix('.bz2.part')
            with temp.open('w+b') as out:
                fetch(url, out)
                out.seek(0)
                if out.read(3) != b'BZh': raise ValueError(f'Arquivo inválido: {url}')
            temp.replace(path)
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
    cli.add_argument('--run', default='2026112706', type=icon_cycle)
    cli.add_argument('--leads', type=int, nargs='+', default=[3,6,9,12,15,18])
    cli.add_argument('--output', type=Path, default=Path(__file__).resolve().parents[1]/'ICON_DATA')
    cli.add_argument('--inventory',action='store_true')
    args = cli.parse_args()
    if args.inventory:
        for row in inventory(args.run,args.leads): print(*row)
    else:
        download(args)

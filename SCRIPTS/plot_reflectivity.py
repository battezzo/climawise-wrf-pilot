#!/usr/bin/env python3
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from zipfile import ZipFile
import argparse,json,re,shutil
import numpy as np
from netCDF4 import Dataset
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import BoundaryNorm,ListedColormap
import matplotlib.patheffects as effects
import cartopy.crs as ccrs
from cartopy.io import shapereader
from shapely.geometry import shape
from shapely.ops import unary_union
from wrf_domains import DOMAINS, DEFAULT_DOMAIN

ZONES={41:'PR',42:'SC',43:'RS',50:'MS',35:'SP'}
CITIES={
 'Cascavel':(-53.455,-24.955),'Toledo':(-53.743,-24.714),'Foz do Iguaçu':(-54.585,-25.547),
 'Medianeira':(-54.094,-25.293),'Santa Helena':(-54.350,-24.856),'Marechal C. Rondon':(-54.057,-24.557),
 'Palotina':(-53.842,-24.289),'Guaíra':(-54.257,-24.081),'Assis Chateaubriand':(-53.523,-24.416),
 'Francisco Beltrão':(-53.055,-26.082),'Pato Branco':(-52.671,-26.229),'Ciudad del Este':(-54.612,-25.516),
 'Puerto Iguazú':(-54.568,-25.599)
}
BOUNDS=np.arange(5,76,5)
COLORS=['#36598b','#357bb0','#16a8d5','#3fbb74','#2b9d4e','#92cf43','#e6db4c','#ffc24b','#fa8f39',
        '#f45c3d','#e63533','#af306e','#b957c8','#e092f0']

def decorate(ax,root,plate):
    config=root/'CONFIG'
    countries=config/'countries'
    if not countries.exists():
        countries.mkdir()
        with ZipFile(config/'world-countries.zip') as archive:
            for name in archive.namelist():
                if not name.startswith('ne_50m_admin_0_countries.'): continue
                (countries/name).write_bytes(archive.read(name))
    reader=shapereader.Reader(countries/'ne_50m_admin_0_countries.shp')
    ax.add_geometries(reader.geometries(),plate,facecolor='none',edgecolor='#151515',linewidth=.85,zorder=5)
    for code in ZONES:
        data=json.loads((config/f'municipios-{code}.geojson').read_text(encoding='utf-8'))
        polygons=[shape(feature['geometry']) for feature in data['features'] if feature.get('geometry')]
        ax.add_geometries(polygons,plate,facecolor='none',edgecolor='#777d84',linewidth=.32,zorder=3)
        ax.add_geometries([unary_union(polygons).boundary],plate,facecolor='none',edgecolor='#22252a',linewidth=.7,zorder=4)

def wrf_time(value):
    return datetime.strptime(value.strip(),'%Y-%m-%d_%H:%M:%S').replace(tzinfo=timezone.utc)

def plot(file,root,init,output_dir=None,domain_id=DEFAULT_DOMAIN):
    domain=DOMAINS[domain_id]
    grid_label=f'{domain.spacing/1000:g}'.replace('.',',')
    with Dataset(file) as nc:
        if float(nc.DX)!=domain.spacing or float(nc.DY)!=domain.spacing:
            raise ValueError(f'Resolução do NetCDF não corresponde ao domínio {domain_id}.')
        refl=nc.variables.get('REFL_10CM')
        if refl is None:raise ValueError('WRF não publicou o diagnóstico REFL_10CM')
        if not len(nc.dimensions['Time']):raise ValueError('O NetCDF ainda não contém um quadro WRF completo.')
        values=np.ma.max(np.ma.masked_invalid(refl[0]),axis=0)
        if values.count()==0:raise ValueError('Sem refletividade válida')
        lat=nc.variables['XLAT'][0]; lon=nc.variables['XLONG'][0]
        utc=wrf_time(nc.variables['Times'][0].tobytes().decode())
        start=wrf_time(nc.getncattr('SIMULATION_START_DATE'))
    local=utc.astimezone(ZoneInfo('America/Sao_Paulo'))
    plate=ccrs.PlateCarree()
    proj=domain.projection()
    fig=plt.figure(figsize=(16,14.76),dpi=100,facecolor='white')
    ax=fig.add_axes([.012,.048,.858,.878],projection=proj,facecolor='white')
    ax.set_extent([float(lon.min()),float(lon.max()),float(lat.min()),float(lat.max())],crs=plate)
    ax.set_aspect('auto')
    ax.spines['geo'].set_edgecolor('#151515')
    ax.spines['geo'].set_linewidth(.85)
    cm=ListedColormap(COLORS)
    cm.set_over('#ffe6ff')
    field=np.ma.masked_less(values,5)
    m=ax.pcolormesh(lon,lat,field,cmap=cm,norm=BoundaryNorm(BOUNDS,cm.N),transform=plate,shading='auto',zorder=2)
    decorate(ax,root,plate)
    cities=CITIES if domain_id.startswith('oeste-pr-') else {
        'Cascavel':CITIES['Cascavel'], 'Curitiba':(-49.27,-25.43), 'Florianópolis':(-48.55,-27.60),
        'Porto Alegre':(-51.23,-30.03), 'São Paulo':(-46.63,-23.55), 'Rio de Janeiro':(-43.17,-22.91),
        'Pouso Alegre':(-45.94,-22.23), 'Juiz de Fora':(-43.34,-21.76),
    }
    if domain_id == 'sp-sul-mg-3km':
        cities = {'São Paulo':(-46.63,-23.55), 'Campinas':(-47.06,-22.91),
                  'São José dos Campos':(-45.89,-23.19), 'Poços de Caldas':(-46.56,-21.79),
                  'Pouso Alegre':(-45.94,-22.23), 'Passos':(-46.61,-20.72),
                  'Varginha':(-45.43,-21.55)}
    for name,(x,y) in cities.items():
        ax.plot(x,y,'.',color='#252831',markersize=4,transform=plate,zorder=6)
        right=name in {'Cascavel','Francisco Beltrão','Palotina','Santa Helena','Puerto Iguazú'}
        ax.text(x+(.04 if right else -.04),y+(.03 if right else -.03),name,
                ha='left' if right else 'right',va='bottom' if right else 'top',
                color='#23262c',fontsize=9,transform=plate,
                path_effects=[effects.withStroke(linewidth=2,foreground='white')],clip_on=True,zorder=7)
    cb=fig.colorbar(m,cax=fig.add_axes([.900,.13,.036,.74]),orientation='vertical',
                    extend='max',ticks=BOUNDS,spacing='uniform')
    cb.ax.tick_params(labelsize=13,length=0,pad=8)
    cb.outline.set_visible(False)
    fig.text(.918,.103,'dBZ',ha='center',fontsize=15,weight='bold')

    fig.text(.012,.982,'Refletividade composta prevista [dBZ]',va='top',fontsize=22)
    fig.text(.012,.951,f'WRF ClimaWise {grid_label} km · ICON Global / DWD',va='top',fontsize=17)
    fig.text(.87,.981,f'Inic.: {start:%Y-%m-%d %H:%M} UTC',ha='right',va='top',fontsize=15)
    fig.text(.87,.952,f'Val.: {utc:%Y-%m-%d %H:%M} UTC',ha='right',va='top',fontsize=15)
    if field.count()==0:
        ax.text(.016,.018,'Sem refletividade a partir de 5 dBZ neste quadro',
                transform=ax.transAxes,fontsize=11,color='#3d424a',zorder=8,
                bbox={'facecolor':'white','edgecolor':'#c0c4cb','pad':5})
    fig.text(.012,.031,f'Rodada ICON: {init:%d/%m/%Y %H:%M} UTC · Validade: {local:%d/%m/%Y %H:%M} Brasília',
             va='center',fontsize=11)
    fig.text(.012,.014,'Previsão numérica experimental · Limites: IBGE / Natural Earth',va='center',fontsize=10,color='#484d55')
    fig.text(.87,.014,'CLIMAWISE  |  meteorologia360.com.br',ha='right',va='center',fontsize=12,weight='bold')
    output=(output_dir or root/'IMAGENS')/f'ClimaWise_WRF_{domain.spacing}m_{utc:%Y%m%d_%H%M}UTC.png'
    output.parent.mkdir(parents=True,exist_ok=True)
    fig.savefig(output,dpi=100)
    plt.close(fig)
    print(f'{output} · máximo {float(values.max()):.1f} dBZ')
    return output

def save_run_summary(root, hours, icon_run):
    outputs = sorted((root/'OUTPUT').glob('wrfout_d01_*.nc'))
    if len(outputs) != 16:
        raise ValueError(f'O período de 15 horas requer 16 quadros NetCDF, encontrados {len(outputs)}.')
    metadata = []
    for path in outputs:
        with Dataset(path) as nc:
            if float(nc.DX) != 2500 or float(nc.DY) != 2500:
                raise ValueError(f'Resolução inesperada em {path.name}')
            data = np.ma.masked_invalid(nc.variables['REFL_10CM'][0])
            if data.count() == 0:
                raise ValueError(f'Sem refletividade válida em {path.name}')
            metadata.append({'file':path.name,'bytes':path.stat().st_size,'maxDbz':float(data.max())})
    elapsed = {}
    for stage in ('wrf-compile','wps-compile','real-short','wrf-short','real-full','wrf-full'):
        log=root/'LOGS'/f'{stage}.log'
        if not log.is_file(): continue
        content=log.read_text(encoding='utf-8',errors='replace')
        wall=re.findall(r'Elapsed \(wall clock\) time \(h:mm:ss or m:ss\):\s*(.+)',content)
        rss=re.findall(r'Maximum resident set size \(kbytes\):\s*(\d+)',content)
        elapsed[stage]={'elapsed':wall[-1] if wall else None,'maxRssKiBReportedByTime':int(rss[-1]) if rss else None}
    total=shutil.disk_usage(root)
    summary={'wrf':'4.7.1','wps':'4.7.0','dxM':2500,'dyM':2500,'mpiRanks':4,
        'iconRunUtc':f'{icon_run:%Y-%m-%dT%H:%M:%SZ}','startUtc':'2026-11-27T09:00:00Z','endUtc':'2026-11-28T00:00:00Z',
        'pngValidHoursUtc':hours,'stages':elapsed,'outputBytes':sum(row['bytes'] for row in metadata),
        'freeBytesOnF':total.free,'frames':metadata}
    (root/'LOGS'/'resumo-execucao.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding='utf-8')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('--hours',type=int,nargs='+',default=[15,17,19,21,23])
    p.add_argument('--frame',type=Path)
    p.add_argument('--domain',choices=DOMAINS,default=DEFAULT_DOMAIN)
    p.add_argument('--output-dir',type=Path)
    p.add_argument('--icon-run',type=datetime.fromisoformat,default='2026-11-27T06:00:00+00:00')
    args=p.parse_args()
    if args.icon_run.tzinfo is None: p.error('Informe o fuso da rodada ICON, por exemplo +00:00.')
    icon_run=args.icon_run.astimezone(timezone.utc)
    if args.frame:
        plot(args.frame,args.root,icon_run,args.output_dir,args.domain)
        raise SystemExit(0)
    if args.domain!=DEFAULT_DOMAIN:
        p.error('Use --frame ou run_daily.sh para o domínio de 3 km.')
    if not 3<=len(set(args.hours))<=5:raise SystemExit('Escolha de três a cinco horários.')
    for hour in args.hours:
        plot(args.root/'OUTPUT'/f'wrfout_d01_2026-11-27_{hour:02d}-00-00.nc',args.root,icon_run,args.output_dir)

    save_run_summary(args.root,args.hours,icon_run)

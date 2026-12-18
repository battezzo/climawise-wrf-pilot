#!/usr/bin/env bash
set -euo pipefail
[[ ${GITHUB_REF_NAME:-} == qa/wrf-parana-sounding-20261218 && ${GITHUB_EVENT_NAME:-} == workflow_dispatch && ${CW_DOMAIN:-} == sul-parana-3km ]] || { echo "isolated pilot only" >&2; exit 2; }
[[ "$1" == 2026121800 ]] || { echo "expected real ICON 18/12 00Z" >&2; exit 2; }
scripts=$(cd -- "$(dirname -- "$0")" && pwd)
export CW_FORECAST_HOURS=3
export CW_ICON_START_LEAD=9
echo "CW_FORECAST_HOURS=3" >> "$GITHUB_ENV"
python3 - "$scripts" <<'PYCONFIG'
from pathlib import Path
import sys
root=Path(sys.argv[1])
for name,old,new in [('configure_domain.py','history_interval=args.benchmark_minutes or 120','history_interval=args.benchmark_minutes or 60'),('run_daily.sh','range(0, int((end-start).total_seconds()/3600)+1, 2)','range(int((end-start).total_seconds()/3600)+1)')]:
    p=root/name
    s=p.read_text()
    assert s.count(old)==1,(name,old)
    p.write_text(s.replace(old,new))
PYCONFIG
# Isolated venv; install before integrating so a missing dependency does not burn compute.
python3 -m venv "$RUNNER_TEMP/sounding-venv"
"$RUNNER_TEMP/sounding-venv/bin/python" -m pip install --disable-pip-version-check --only-binary=:all: numpy==1.26.4 scipy==1.13.1 pandas==2.2.3 xarray==2024.11.0 matplotlib==3.9.4 netCDF4==1.7.2 metpy==1.7.1 pint==0.24.4
"$RUNNER_TEMP/sounding-venv/bin/python" -m pip check
"$RUNNER_TEMP/sounding-venv/bin/python" -c 'import numpy, netCDF4, metpy, matplotlib, scipy; from metpy.plots import SkewT, Hodograph; assert numpy.__version__ == "1.26.4"; print("Sounding dependencies validated", numpy.__version__, netCDF4.__version__, metpy.__version__)'
metrics="$RUNNER_TEMP/wrf-pilot-metrics.txt"
start=$(date +%s)
bash "$scripts/run_daily.sh" "$1"
root="$CW_PUBLISH_ROOT/$CW_DOMAIN/${CW_FORECAST_HOURS}h/$1"
cat > "$RUNNER_TEMP/extract_cascavel.py" <<'PYEXTRACT'
import json, math, sys
from pathlib import Path
from datetime import datetime, timezone, timedelta
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from netCDF4 import Dataset
from metpy.plots import SkewT, Hodograph
from metpy.units import units
import metpy.calc as mp

def require(x, msg):
    if not x: raise ValueError(msg)

def arr(nc,key,idx):
    a=np.ma.asarray(nc.variables[key][idx])
    require(not np.ma.is_masked(a) and np.isfinite(a).all(),f'invalid {key}')
    return np.asarray(a,dtype=float)

def profile(file, cycle, target=(-24.9555,-53.4552)):
    with Dataset(file) as nc:
        require(abs(float(nc.DX)-3000)<1 and abs(float(nc.DY)-3000)<1,'not WRF 3km')
        require(len(nc.dimensions['Time'])==1,'unexpected Time dimension')
        valid=datetime.strptime(nc.variables['Times'][0].tobytes().decode(),'%Y-%m-%d_%H:%M:%S').replace(tzinfo=timezone.utc)
        init=datetime.strptime(cycle,'%Y%m%d%H').replace(tzinfo=timezone.utc)
        require(init+timedelta(hours=9)<=valid<=init+timedelta(hours=12),'wrong forecast time')
        lats=arr(nc,'XLAT',(0,slice(None),slice(None))); lons=arr(nc,'XLONG',(0,slice(None),slice(None)))
        def sin2(x): return np.sin(np.radians(x)/2)**2
        a=sin2(lats-target[0])+np.cos(np.radians(lats))*math.cos(math.radians(target[0]))*sin2(lons-target[1])
        j,i=np.unravel_index(a.argmin(),a.shape)
        dist=6371*2*math.asin(float(np.sqrt(a[j,i])))
        require(dist<4.5,'site not in domain')
        key=(0,slice(None),j,i); sf=(0,j,i)
        pressure=(arr(nc,'P',key)+arr(nc,'PB',key))/100.
        theta=arr(nc,'T',key)+300.
        temp=theta*(pressure/1000.)**(287.05/1004.)
        mix=arr(nc,'QVAPOR',key)
        require(np.all(mix>=0),'negative water vapor')
        c=arr(nc,'COSALPHA',sf); s=arr(nc,'SINALPHA',sf)
        u=arr(nc,'U',(0,slice(None),j,slice(i,i+2))).mean(axis=-1)
        v=arr(nc,'V',(0,slice(None),slice(j,j+2),i)).mean(axis=-1)
        ue=u*c-v*s; vn=v*c+u*s
        zw=(arr(nc,'PH',key)+arr(nc,'PHB',key))/9.80665
        height=(zw[:-1]+zw[1:])/2
        terrain=float(arr(nc,'HGT',sf))
        p0=float(arr(nc,'PSFC',sf))/100.
        t0=float(arr(nc,'T2',sf)); q0=float(arr(nc,'Q2',sf))
        u10=float(arr(nc,'U10',sf)); v10=float(arr(nc,'V10',sf))
        require(len(pressure)>=25 and pressure[0]<p0 and np.all(np.diff(pressure)<0) and np.all(np.diff(height)>0),'invalid vertical profile')
        require(height[0]-terrain>2 and q0>=0,'invalid surface')
        p=np.r_[p0,pressure]; t=np.r_[t0,temp]; q=np.r_[q0,mix]; z=np.r_[terrain+2,height]; u=np.r_[u10*c-v10*s,ue]; v=np.r_[v10*c+u10*s,vn]
        td=mp.dewpoint(mp.vapor_pressure(p*units.hPa,q*units.dimensionless)).to('degC').m
        require(np.all(np.isfinite(td)),'invalid dewpoint')
        return dict(pressure=p,temperature=t-273.15,dewpoint=td,height=z,height_agl=z-terrain,wind_height_agl=np.r_[10,height-terrain],u=u,v=v,valid=valid,init=init,distance=dist,grid_lat=float(lats[j,i]),grid_lon=float(lons[j,i]),terrain=terrain,row=int(j),col=int(i))

def draw(profile,out):
    p=profile['pressure']*units.hPa;t=profile['temperature']*units.degC;td=profile['dewpoint']*units.degC
    z=profile['wind_height_agl']*units.m;u=profile['u']*units('m/s');v=profile['v']*units('m/s')
    parcel=mp.parcel_profile(p,t[0],td[0]).to('degC')
    cape,cin=mp.surface_based_cape_cin(p,t,td)
    p_lcl,t_lcl=mp.lcl(p[0],t[0],td[0])
    metrics={'SBCAPE_Jkg':float(cape.to('J/kg').m),'SBCIN_Jkg':float(cin.to('J/kg').m),'LCL_hPa':float(p_lcl.m)}
    for h in (1000,3000,6000):
        du,dv=mp.bulk_shear(p,u,v,height=z,depth=(h-10)*units.m)
        metrics[f'shear_0_{h}m_kt']=float(np.hypot(du,dv).to('knots').m)
    require(all(np.isfinite(x) for x in metrics.values()),'nonfinite diagnostics')
    fig=plt.figure(figsize=(13,9))
    fig.patch.set_facecolor('#0d1729')
    axpos=[.05,.18,.56,.72]
    skew=SkewT(fig,rotation=40,rect=axpos)
    skew.plot(p,t,'#ff705d',linewidth=2.5,label='Temperatura');skew.plot(p,td,'#47d7a4',linewidth=2.5,label='Ponto de orvalho');skew.plot(p,parcel,'#bdacff',linewidth=1.2,label='Parcela de superfície')
    skew.plot_barbs(p[::3],u[::3].to('knots'),v[::3].to('knots'))
    skew.ax.set_ylim(1050,100);skew.ax.set_xlim(-50,48)
    skew.plot_dry_adiabats(alpha=.22);skew.plot_moist_adiabats(alpha=.2);skew.plot_mixing_lines(alpha=.18)
    skew.shade_cape(p,t,parcel,alpha=.15);skew.shade_cin(p,t,parcel,td,alpha=.13)
    skew.ax.legend(loc='lower left',fontsize=9);skew.ax.set_ylabel('Pressão (hPa)');skew.ax.set_xlabel('Temperatura (°C)')
    ax=fig.add_axes([.66,.48,.30,.40]);u_kt=u.to('knots');v_kt=v.to('knots')
    sel=z<=12000*units.m; bound=max(40,float(np.ceil(max(np.abs(u_kt[sel].m).max(),np.abs(v_kt[sel].m).max())/10)*10))
    h=Hodograph(ax,component_range=bound);h.add_grid(increment=10);h.plot_colormapped(u_kt[sel],v_kt[sel],z[sel].to('km'),cmap='viridis');ax.set_title('Hodógrafo • vento em nós',fontsize=12,color='white');ax.set_facecolor('#f2f5f9')
    valid=profile['valid']; init=profile['init']; local=valid.astimezone(timezone(timedelta(hours=-3)))
    fig.text(.05,.95,'ClimaWise  |  Sondagem prevista pelo WRF/ICON Paraná 3 km',color='white',fontsize=19,weight='bold')
    fig.text(.05,.917,f'Cascavel–PR · {local:%d/%m/%Y %H:%M} BRT  | Rodada ICON {init:%d/%m/%Y %HZ} · {profile["distance"]:.2f} km do alvo',color='#bdcce5',fontsize=11)
    fig.text(.64,.42,'Diagnósticos previstos (parcela de superfície)',color='#9bc9ff',fontsize=12,weight='bold')
    lines=[f'SBCAPE: {metrics["SBCAPE_Jkg"]:.0f} J/kg',f'SBCIN: {metrics["SBCIN_Jkg"]:.0f} J/kg',f'LCL: {metrics["LCL_hPa"]:.0f} hPa',*[f'Cisalhamento 10m–{hh} km: {metrics[f"shear_0_{hh*1000}m_kt"]:.1f} kt' for hh in (1,3,6)]]
    fig.text(.64,.395,'\n'.join(lines),color='white',fontsize=12,linespacing=1.6,va='top')
    fig.text(.05,.045,'PILOTO QA • não é balão observado • níveis reais do wrfout; vento superficial a 10m. Sem publicação.',fontsize=11,color='#bdcce5')
    fig.savefig(out,dpi=150,facecolor=fig.get_facecolor());plt.close(fig)
    data={k:(v.tolist() if isinstance(v,np.ndarray) else v.isoformat() if isinstance(v,datetime) else v) for k,v in profile.items()}; data.update(metrics=metrics,source='WRF ClimaWise / ICON Global DWD',gridMeters=3000,domain='sul-parana-3km',location='Cascavel-PR',experimental=True)
    out.with_suffix('.json').write_text(json.dumps(data,indent=2,ensure_ascii=False,allow_nan=False))
    return data

if __name__=='__main__':
    root=Path(sys.argv[1]); cycle=sys.argv[2]; files=sorted((root/'OUTPUT').glob('wrfout_d01_*.nc')); require(len(files)==4,'expected four true hourly wrfout')
    out=root/'IMAGENS';out.mkdir(exist_ok=True); results=[]
    for path in files:
        prof=profile(path,cycle)
        png=out/f'ClimaWise_Sondagem_Cascavel_QA_{prof["valid"]:%Y%m%d_%H%M}UTC.png'
        data=draw(prof,png); results.append({'png':'IMAGENS/'+png.name,'profile':data})
    m=json.loads((root/'manifest.json').read_text());m['qa_pilot_only']=True;m['soundings']=results
    (root/'manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    print(f'Validated {len(results)} actual hourly WRF profiles')
PYEXTRACT
"$RUNNER_TEMP/sounding-venv/bin/python" "$RUNNER_TEMP/extract_cascavel.py" "$root" "$1"
printf 'QA only: real WRF Paraná 3km / ICON %s, 3h, processing including sounding %s s. NO PUBLICATION.
' "$1" "$(( $(date +%s) - start ))" | tee "$metrics"

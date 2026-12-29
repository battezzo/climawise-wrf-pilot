"""QA regional WRF extraction. No network/deployment; output is encrypted by default.
Private arrays are never an Actions artifact. Real runs require exact 13 hourly 3-km files.
"""
import argparse,hashlib,json,math,os,subprocess,tempfile,zipfile
from pathlib import Path
from datetime import datetime,timedelta,timezone
import numpy as np
from netCDF4 import Dataset
from scipy.spatial import cKDTree
import metpy.calc as mp
from metpy.units import units
P=Path(__file__).resolve().parent
def req(v,msg):
 if not v:raise ValueError(msg)
def arr(d,k):
 a=np.ma.asarray(d[k][0]);req(not np.ma.is_masked(a) and np.isfinite(a).all(),f'invalid {k}')
 return np.asarray(a,dtype=np.float64)
def xyz(lat,lon):
 p=np.deg2rad(lat);m=np.deg2rad(lon)
 return np.column_stack([np.cos(p)*np.cos(m),np.cos(p)*np.sin(m),np.sin(p)])
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def fmt(t):return t.isoformat().replace('+00:00','Z')
def time(s):return datetime.strptime(s,'%Y-%m-%d_%H:%M:%S').replace(tzinfo=timezone.utc)
def pack(data):return json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
def seats(path):
 m=json.loads(path.read_text());req(len(m['municipalities'])==399 and len({q['id'] for q in m['municipalities']})==399,'IBGE catalogue must contain exactly 399 unique seats')
 return m
def read_frame(path,start,valid,places,grid=None,fixture=False):
 with Dataset(path) as d:
  req(float(d.DX)==float(d.DY)==3000,'not 3 km WRF')
  req(len(d.dimensions['Time'])==1,'invalid Time')
  req(time(d['Times'][0].tobytes().decode())==valid,'incorrect time')
  req(time(d.getncattr('SIMULATION_START_DATE'))==start,'incorrect integration start')
  req(bool(getattr(d,'CW_SYNTHETIC_FIXTURE',0))==fixture,'fixture/real mismatch')
  lat,lon=arr(d,'XLAT'),arr(d,'XLONG')
  req(lat.shape==lon.shape==(220,280),'incorrect WRF Paraná mass grid')
  if grid:
   req(np.allclose(lat,grid[0],atol=1e-6,rtol=0) and np.allclose(lon,grid[1],atol=1e-6,rtol=0),'grid drift')
   locations=grid[2]
  else:
   tree=cKDTree(xyz(lat.ravel(),lon.ravel()));dist,k=tree.query(xyz([q['lat'] for q in places],[q['lon'] for q in places]))
   dist=6371*2*np.arcsin(np.minimum(dist/2,1));j,i=np.unravel_index(k,lat.shape)
   locations=[]
   for n,q in enumerate(places):
    row,col=int(j[n]),int(i[n]);edge=min(row,col,lat.shape[0]-1-row,lat.shape[1]-1-col)
    ok=dist[n]<=2.5 and edge>=5
    locations.append(dict(**q,row=row,col=col,distanceKm=round(float(dist[n]),3),gridLat=round(float(lat[row,col]),6),gridLon=round(float(lon[row,col]),6),edgeCells=edge,available=bool(ok),reason=None if ok else 'outside_grid_or_lateral_boundary_buffer'))
   grid=(lat,lon,locations)
  accepted=[q for q in locations if q['available']]
  req(accepted,'no covered seats')
  j=np.array([q['row'] for q in accepted]);i=np.array([q['col'] for q in accepted])
  def s(k):return arr(d,k)[j,i]
  def a(k):return arr(d,k)[:,j,i]
  pr=(a('P')+a('PB'))/100.
  t=(a('T')+300.)*(pr/1000.)**(287.05/1004.)
  q=a('QVAPOR');c,sn=s('COSALPHA'),s('SINALPHA')
  req(np.allclose(c*c+sn*sn,1,atol=.005),'invalid wind rotation')
  U=arr(d,'U');V=arr(d,'V')
  u=(U[:,j,i]+U[:,j,i+1])/2;v=(V[:,j,i]+V[:,j+1,i])/2
  z=(a('PH')+a('PHB'))/9.80665;z=(z[:-1]+z[1:])/2
  terrain=s('HGT');ps=s('PSFC')/100.;ts=s('T2');qs=s('Q2');u10=s('U10');v10=s('V10')
  req(pr.shape[0]==39 and np.all(np.diff(pr,axis=0)<0) and np.all(pr[0]<ps) and np.all(np.diff(z,axis=0)>0) and np.all(z[0]-terrain>10),'invalid vertical profile geometry')
  req(np.all(q>=0) and np.all(qs>=0),'negative moisture')
  P0=np.vstack([ps,pr]);T0=np.vstack([ts,t]);Q0=np.vstack([qs,q]);Z0=np.vstack([terrain+2,z]);WZ=np.vstack([np.full_like(terrain,10),z-terrain])
  U0=np.vstack([u10*c-v10*sn,u*c-v*sn]);V0=np.vstack([v10*c+u10*sn,v*c+u*sn])
  dew=mp.dewpoint(mp.vapor_pressure(P0*units.hPa,Q0*units.dimensionless)).to('degC').m
  req(all(np.isfinite(v).all() for v in (P0,T0,dew,Z0,WZ,U0,V0)),'nonfinite')
  req(np.all((P0>=25)&(P0<1100)) and np.all((T0>140)&(T0<350)) and np.all(dew<T0-273.15+3),'unphysical profile')
  profiles={}
  for n,r in enumerate(accepted):
   dct={name:np.round(a[:,n],2).tolist() for name,a in [('pressure',P0),('temperature',T0-273.15),('dewpoint',dew),('height',Z0),('height_agl',Z0-terrain),('wind_height_agl',WZ),('u',U0),('v',V0)]}
   req(np.all(np.diff(dct['pressure'])<0) and np.all(np.diff(dct['height'])>0),'rounded profile invalid')
   dct.update(valid=fmt(valid),terrain=round(float(terrain[n]),2));profiles[r['id']]=dct
  return grid,profiles
def aws_encrypt_copy(zipname,cert,output,tmp):
 # Separate single-recipient CMS: unchanged original recipient and compatible legacy parser.
 # AWS failure never removes/replaces the original artifact.
 try:
  req(cert.is_file() and not cert.is_symlink(),'invalid AWS public cert')
  req(not output.exists() and not output.is_symlink(),'AWS artifact already exists')
  subprocess.run(['openssl','x509','-in',str(cert),'-noout','-checkend','86400'],check=True,stdout=subprocess.DEVNULL)
  cipher=Path(tmp)/'payload-aws.cms'
  subprocess.run(['openssl','cms','-encrypt','-binary','-aes-256-gcm','-in',str(zipname),'-outform','DER','-out',str(cipher),'-recip',str(cert),'-keyopt','rsa_padding_mode:oaep','-keyopt','rsa_oaep_md:sha256'],check=True)
  cipher.chmod(0o600)
  output.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
  os.replace(cipher,output)
  print('AWS ciphertext ready',output.stat().st_size,sha(output))
  return True
 except (ValueError,OSError,subprocess.CalledProcessError):
  print('WARNING: AWS ciphertext unavailable; original recipient artifact preserved.')
  return False
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--root',required=True,type=Path,help='cycle directory with OUTPUT');ap.add_argument('--cycle',required=True);ap.add_argument('--seats',default=P/'municipios-pr.json',type=Path);ap.add_argument('--output',required=True,type=Path);ap.add_argument('--recipient-cert',type=Path);ap.add_argument('--aws-recipient-cert',type=Path);ap.add_argument('--aws-output',type=Path);ap.add_argument('--fixture',action='store_true');a=ap.parse_args()
 req(a.fixture or a.recipient_cert is not None,'recipient public certificate REQUIRED for real data')
 req(bool(a.aws_recipient_cert)==bool(a.aws_output),'AWS certificate/output pair required')
 req(not a.aws_output or (a.recipient_cert is not None and a.aws_output.name==a.output.name and a.aws_output.resolve()!=a.output.resolve()),'AWS output must be a distinct CMS with same basename')
 req(a.output.suffix==('.cms' if a.recipient_cert else '.zip'),'output extension must match format')
 init=datetime.strptime(a.cycle,'%Y%m%d%H').replace(tzinfo=timezone.utc);req(init.hour==0,'only ICON 00Z')
 start=init+timedelta(hours=9);hours=13
 expected=[start+timedelta(hours=h) for h in range(hours)]
 source_manifest=json.loads((a.root/'manifest.json').read_text())
 req(source_manifest['domain']=='sul-parana-3km' and source_manifest['gridMeters']==3000 and datetime.fromisoformat(source_manifest['iconRunUtc'])==init and datetime.fromisoformat(source_manifest['wrfStartUtc'])==start and datetime.fromisoformat(source_manifest['wrfEndUtc'])==expected[-1],'cycle mismatch')
 if not a.fixture: req([datetime.fromisoformat(f['validUtc']) for f in source_manifest['frames']]==expected,'reflectivity manifest is not complete or out of order')
 files=sorted((a.root/'OUTPUT').glob('wrfout_d01_*.nc'));req(len(files)==hours,'incomplete 13-hour WRF file set')
 m=seats(a.seats);places=m['municipalities'];profiles={};grid=None
 for f,t in zip(files,expected):
  grid,frame=read_frame(f,start,t,places,grid,a.fixture)
  for key,prof in frame.items():profiles.setdefault(key,[]).append(prof)
  print('validated frame',fmt(t),'covered',len(frame),flush=True)
 coverage=grid[2];covered={q['id'] for q in coverage if q['available']};req(len(covered)==399,'not all 399 official seats covered; preserve previous package')
 req(set(profiles)==covered and all(len(p)==hours for p in profiles.values()),'incomplete coverage')
 manifest=dict(schemaVersion=1,product='WRF municipal forecast soundings',source='SYNTHETIC_QA_FIXTURE_NOT_FORECAST' if a.fixture else 'WRF ClimaWise / ICON Global DWD',forecast=not a.fixture,fixture=a.fixture,domain='sul-parana-3km',gridMeters=3000,cycle=a.cycle,iconRunUtc=fmt(init),wrfStartUtc=fmt(start),wrfEndUtc=fmt(expected[-1]),times=[fmt(t) for t in expected],municipalityCount=399,coveredCount=len(covered),boundaryBufferCells=5,maxNearestKm=2.5,sourceMunicipalities=m['source'],municipalities=coverage,units={'pressure':'hPa','temperature':'degC','dewpoint':'degC','height':'m AMSL','height_agl':'m AGL','wind_height_agl':'m AGL','u':'m/s east','v':'m/s north'},files=[])
 a.output.parent.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(prefix='.wrf-sounding-private-',dir=a.output.parent) as tmp:
  os.chmod(tmp,0o700);zipname=Path(tmp)/'payload.zip'
  with zipfile.ZipFile(zipname,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
   for q in coverage:
    k=q['id']
    if k not in covered:continue
    data=pack(dict(fixture=a.fixture,cycle=a.cycle,id=k,name=q['name'],gridLat=q['gridLat'],gridLon=q['gridLon'],distanceKm=q['distanceKm'],profiles=profiles[k]));file=f'profiles/{k}.json';z.writestr(file,data)
    manifest['files'].append(dict(file=file,sha256=hashlib.sha256(data).hexdigest()))
   z.writestr('manifest.json',pack(manifest))
  os.chmod(zipname,0o600)
  with zipfile.ZipFile(zipname) as z:
   req(z.testzip() is None and len(z.namelist())==len(covered)+1,'bad payload ZIP')
   for entry in manifest['files']:req(hashlib.sha256(z.read(entry['file'])).hexdigest()==entry['sha256'],'bad hash')
  plaintext_size=zipname.stat().st_size
  if a.recipient_cert:
   cipher=Path(tmp)/'payload.cms'
   subprocess.run(['openssl','cms','-encrypt','-binary','-aes-256-gcm','-in',str(zipname),'-outform','DER','-out',str(cipher),'-recip',str(a.recipient_cert),'-keyopt','rsa_padding_mode:oaep','-keyopt','rsa_oaep_md:sha256'],check=True)
   os.chmod(cipher,0o600);os.replace(cipher,a.output)
   if a.aws_output:
    aws_encrypt_copy(zipname,a.aws_recipient_cert,a.aws_output,tmp)
  else:os.replace(zipname,a.output)
 print(json.dumps(dict(covered=len(covered),outside=399-len(covered),hours=hours,profiles=len(covered)*hours,compressedBytes=plaintext_size,encrypted=bool(a.recipient_cert),outputBytes=a.output.stat().st_size,sha256=sha(a.output),fixture=a.fixture)))
if __name__=='__main__':main()


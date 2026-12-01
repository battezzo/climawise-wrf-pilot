#!/usr/bin/env python3
from datetime import datetime, timedelta
from pathlib import Path
import argparse
from math import isqrt
from wrf_domains import DOMAINS, DEFAULT_DOMAIN

def write(args):
    domain = DOMAINS[args.domain]
    east_west = args.points or domain.east_west
    north_south = args.points or domain.north_south
    ranks_y = next(candidate for candidate in range(isqrt(args.mpi_ranks), 0, -1)
                   if args.mpi_ranks % candidate == 0)
    ranks_x = args.mpi_ranks // ranks_y
    folder=args.output
    folder.mkdir(parents=True,exist_ok=True)
    start=datetime.strptime(args.start,'%Y-%m-%d_%H:%M:%S')
    end=datetime.strptime(args.end,'%Y-%m-%d_%H:%M:%S')
    if args.benchmark_minutes:
        end=start+timedelta(minutes=args.benchmark_minutes)
    hours=int((end-start).total_seconds()//3600)
    minutes=int((end-start).total_seconds()//60)%60
    history_interval=args.benchmark_minutes or 60
    (folder/'namelist.wps').write_text(f'''&share
 wrf_core = 'ARW',
 max_dom = 1,
 start_date = '{args.start}',
 end_date = '{args.end}',
 interval_seconds = 10800,
 io_form_geogrid = 2,
/
&geogrid
 parent_id = 1,
 parent_grid_ratio = 1,
 i_parent_start = 1,
 j_parent_start = 1,
 e_we = {east_west},
 e_sn = {north_south},
 geog_data_res = 'default',
 dx = {domain.spacing},
 dy = {domain.spacing},
 map_proj = 'lambert',
 ref_lat = {domain.latitude},
 ref_lon = {domain.longitude},
 truelat1 = {domain.true_latitudes[0]},
 truelat2 = {domain.true_latitudes[1]},
 stand_lon = {domain.longitude},
 geog_data_path = '{args.geog}',
/
&ungrib
 out_format = 'WPS',
 prefix = 'ICON',
/
&metgrid
 fg_name = 'ICON',
 io_form_metgrid = 2,
/
''')
    (folder/'namelist.input').write_text(f'''&time_control
 run_days = 0,
 run_hours = {hours},
 run_minutes = {minutes},
 start_year = {start.year},
 start_month = {start.month},
 start_day = {start.day},
 start_hour = {start.hour},
 start_minute = {start.minute},
 end_year = {end.year},
 end_month = {end.month},
 end_day = {end.day},
 end_hour = {end.hour},
 end_minute = {end.minute},
 interval_seconds = 10800,
 input_from_file = .true.,
 history_interval = {history_interval},
 frames_per_outfile = 1,
 restart = .false.,
 restart_interval = 360,
 io_form_history = 2,
 io_form_restart = 2,
 io_form_input = 2,
 io_form_boundary = 2,
/
&domains
 time_step = {args.step},
 max_dom = 1,
 e_we = {east_west},
 e_sn = {north_south},
 e_vert = 40,
 p_top_requested = 5000,
 num_metgrid_levels = {args.metlevels},
 num_metgrid_soil_levels = {args.soillevels},
 dx = {domain.spacing},
 dy = {domain.spacing},
 grid_id = 1,
 parent_id = 0,
 i_parent_start = 1,
 j_parent_start = 1,
 parent_grid_ratio = 1,
 parent_time_step_ratio = 1,
 feedback = 0,
 smooth_option = 0,
 nproc_x = {ranks_x},
 nproc_y = {ranks_y},
/
&physics
 mp_physics = 8,
 ra_lw_physics = 4,
 ra_sw_physics = 4,
 radt = 10,
 sf_sfclay_physics = 1,
 sf_surface_physics = 2,
 bl_pbl_physics = 1,
 bldt = 0,
 cu_physics = 0,
 cudt = 0,
 isfflx = 1,
 ifsnow = 1,
 icloud = 1,
 surface_input_source = 1,
 num_soil_layers = 4,
 sf_urban_physics = 0,
 do_radar_ref = 1,
/
&fdda
/
&dynamics
 hybrid_opt = 2,
 w_damping = 1,
 diff_opt = 2,
 km_opt = 4,
 diff_6th_opt = 2,
 diff_6th_factor = 0.12,
 base_temp = 290.,
 damp_opt = 3,
 zdamp = 5000.,
 dampcoef = 0.2,
 khdif = 0,
 kvdif = 0,
 non_hydrostatic = .true.,
 moist_adv_opt = 1,
 scalar_adv_opt = 1,
/
&bdy_control
 spec_bdy_width = 5,
 specified = .true.,
 nested = .false.,
/
&namelist_quilt
 nio_tasks_per_group = 0,
 nio_groups = 1,
/
''')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('--geog',default='/srv/climawise-wrf/geog')
    p.add_argument('--start',default='2026-11-27_09:00:00')
    p.add_argument('--end',default='2026-11-28_00:00:00')
    p.add_argument('--domain',choices=DOMAINS,default=DEFAULT_DOMAIN)
    p.add_argument('--points',type=int)
    p.add_argument('--step',type=int,default=12)
    p.add_argument('--benchmark-minutes',type=int,choices=range(1,60))
    p.add_argument('--mpi-ranks',type=int,choices=range(1,65),default=4)
    p.add_argument('--metlevels',type=int,default=19)
    p.add_argument('--soillevels',type=int,default=8)
    write(p.parse_args())

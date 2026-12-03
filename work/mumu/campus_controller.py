"""Free local MuMu controller. Default commands only inspect/preview."""
import argparse
import csv
import json
import math
from pathlib import Path
import sys
import time
import threading
import numpy as np
from mumu_bridge import MuMu, LAB, distance, checked_point, save_json
from campus_vision import camera_from_samples, target_position, offset_point, map_translation, detect_markers, east_north, camera_at_checkpoint, confirm_same_map_scale
from campus_routes import RoadGraph, preview, write_csv

VALIDATION=LAB/'validation'
CAMERA=VALIDATION/'campus-camera.json'
GRAPH=VALIDATION/'campus-visible-roads.json'
PREPARATION='run.xbud.android/.mvp.ui.sport.run.RunStartActivity'
ADVANCED='run.xbud.android/.mvp.ui.sport.run.RunAdvancedActivity'

class EventLog:
    def __init__(self,path):self.file=Path(path).open('w',encoding='utf8');self.lock=threading.Lock();self.start=time.monotonic()
    def emit(self,event,**data):
        with self.lock:
            self.file.write(json.dumps({'event':event,'elapsed_s':round(time.monotonic()-self.start,3),**data},ensure_ascii=False)+'\n');self.file.flush()
    def close(self):self.file.close()

class Shakes:
    """Run shake commands separately so screenshots cannot delay their cadence."""
    def __init__(self,mumu,cadence,log):
        self.stop=threading.Event();self.error=None;self.count=0
        def work():
            try:
                interval=60/cadence;start=time.monotonic();tick=0.
                while not self.stop.wait(max(0,start+tick-time.monotonic())):
                    mumu.shake();self.count+=1;log.emit('shake',count=self.count)
                    tick=(math.floor((time.monotonic()-start)/interval)+1)*interval
            except Exception as e:self.error=e;self.stop.set()
        self.thread=threading.Thread(target=work,name='mumu-local-shakes',daemon=False) if cadence else None
    def start(self):
        if self.thread:self.thread.start()
    def close(self):
        self.stop.set()
        if self.thread and self.thread.ident is not None:self.thread.join()

def geometry_check(before,after,gps_before,gps_after,camera):
    delta=east_north(gps_before,gps_after)
    if np.linalg.norm(delta)<12:return False
    shift,confidence=map_translation(before,after)
    a=detect_markers(before)['current'];b=detect_markers(after)['current']
    measured=np.array([b['x']-a['x'],b['y']-a['y']])-shift
    expected=np.asarray(camera['pixels_per_meter_matrix'])@delta
    error=float(np.linalg.norm(measured-expected))
    # Android GPS updates before the app's map animation; allow ~8 m of
    # asynchronous rendering at the calibrated 1.84 px/m, but reject zoom jumps.
    allowance=8*max(np.linalg.svd(np.asarray(camera['pixels_per_meter_matrix']),compute_uv=False))
    if error>max(allowance,np.linalg.norm(expected)*.25):
        raise ValueError(f'Map scale/rotation changed (geometry error {error:.1f} px). Stop and recalibrate on preparation map.')
    return True

def plan(mumu,camera,graph,speed):
    mumu.require_preparation();gps=mumu.gps()
    image=mumu.screenshot(VALIDATION/'latest-target.png');target=target_position(image,gps,camera)
    route,stats=graph.route(gps,target)
    preview(VALIDATION/'路线预览.html',graph,route,stats,speed)
    write_csv(VALIDATION/'current-checkpoint-route.csv',route)
    save_json(VALIDATION/'latest-plan.json',{'target':target,'stats':stats,'route':route,'field_verified':False})
    print(json.dumps({'preview':str(VALIDATION/'路线预览.html'),'route_csv':str(VALIDATION/'current-checkpoint-route.csv'),**stats},ensure_ascii=False,indent=2),flush=True)
    return route,stats

def follow(mumu,camera,graph,args):
    expected=PREPARATION if args.preparation_test else ADVANCED
    if mumu.activity()!=expected:
        raise ValueError('Open the preparation map for --preparation-test, or manually start 学分跑 and show its map. This script never clicks Start.')
    if args.preparation_test and (args.max_seconds>15 or args.max_meters>25 or args.cadence):
        raise ValueError('Preparation test must use max-seconds <=15, max-meters <=25 and cadence=0.')
    origin=mumu.gps();fix=origin
    frame=mumu.screenshot();target=target_position(frame,fix,camera)
    session=VALIDATION/time.strftime('controller-%Y%m%d-%H%M%S');session.mkdir()
    frame.save(session/'initial.png')
    log=EventLog(session/'events.jsonl');shakes=Shakes(mumu,args.cadence,log)
    started=time.monotonic();traveled=0.;changes=0;reason='';previous_frame=frame;previous_fix=fix
    previous_sample=started;arrived_at=None;last_refinement=started;geometry_failures=0
    try:
        route,stats=graph.route(fix,target);route_progress=0.
        cumulative=[0.]
        for a,b in zip(route,route[1:]):cumulative.append(cumulative[-1]+distance(a,b))
        log.emit('start',mode='preparation-test' if args.preparation_test else 'active-advanced-map',gps=fix,target=target,route=route)
        shakes.start()
        while True:
            if shakes.error:raise RuntimeError('Shake worker failed: '+str(shakes.error))
            if mumu.activity()!=expected:raise ValueError('Foreground page changed. No more locations will be sent.')
            elapsed=time.monotonic()-started
            if elapsed>=args.max_seconds:reason='time_limit';break
            if traveled>=args.max_meters:reason='distance_limit';break
            before=time.monotonic();fix=mumu.gps();frame=mumu.screenshot(session/'latest.png')
            candidate=target_position(frame,fix,camera)
            gap=distance(candidate,target)
            remaining=distance(fix,target)
            if gap>15:
                if remaining>45:raise ValueError('Target shifted before arrival: zoom changed, or checkpoint reading is unreliable.')
                time.sleep(3)
                fix=mumu.gps();frame=mumu.screenshot(session/'checkpoint-switch.png')
                try:camera=camera_at_checkpoint(frame,fix,target,camera)
                except ValueError:
                    evidence=confirm_same_map_scale(previous_frame,frame)
                    log.emit('camera_scale_confirmed_from_landmarks',**evidence)
                candidate=target_position(frame,fix,camera)
                log.emit('camera_updated',camera=camera)
                target=candidate;changes+=1;arrived_at=None;log.emit('target_changed',count=changes,target=target)
                route,stats=graph.route(fix,target);route_progress=0.;cumulative=[0.]
                for a,b in zip(route,route[1:]):cumulative.append(cumulative[-1]+distance(a,b))
                previous_frame=frame;previous_fix=fix;last_refinement=before;geometry_failures=0
            else:
                try:
                    checked=geometry_check(previous_frame,frame,previous_fix,fix,camera)
                    if checked:previous_frame=frame;previous_fix=fix;geometry_failures=0
                except ValueError as e:
                    if 'scale/rotation changed' not in str(e):raise
                    geometry_failures+=1;log.emit('geometry_pending',consecutive=geometry_failures,detail=str(e))
                    if geometry_failures>=3:raise
                # Gradually refine the endpoint as map/GPS lag and registration
                # errors decrease, without resetting every GPS update.
                if gap>2 and before-last_refinement>6:
                    target={**target,**{k:target[k]*.7+candidate[k]*.3 for k in ('longitude','latitude')}}
                    route,stats=graph.route(fix,target);route_progress=0.;cumulative=[0.]
                    for a,b in zip(route,route[1:]):cumulative.append(cumulative[-1]+distance(a,b))
                    last_refinement=before;log.emit('target_refined',target=target)
            if remaining<4 and gap<=15:
                if arrived_at is None:arrived_at=before;log.emit('arrival_wait',distance_m=remaining)
                if before-arrived_at>20:raise ValueError('Reached target vicinity but no new checkpoint appeared in 20 seconds.')
                time.sleep(.5);continue
            # Distance advances by wall time, but never catches up by teleporting
            # after a slow UI/ADB operation. One update cannot exceed 3 seconds.
            dt=min(3.,max(.25,before-previous_sample));step=min(args.speed*dt,args.max_meters-traveled)
            step=min(step,cumulative[-1]-route_progress);route_progress+=step
            point=interpolate(route,cumulative,route_progress)
            mumu.location(point);traveled+=step
            log.emit('location',requested_wgs84=point,gps_before=fix,target_distance_m=remaining,traveled_command_m=traveled,route_distance_m=stats['distance_m'])
            print(f'{elapsed:6.1f}s  moved {traveled:6.1f}m  checkpoint {remaining:6.1f}m  changes {changes}  shakes {shakes.count}',flush=True)
            previous_sample=before
            time.sleep(max(.05,1.-(time.monotonic()-before)))
        log.emit('stopped',reason=reason,commanded_meters=traveled,checkpoint_changes=changes,accepted_shakes=shakes.count)
    except BaseException as e:
        log.emit('stopped',reason=type(e).__name__,detail=str(e));raise
    finally:
        shakes.close()
        if not args.preparation_test and mumu.activity()==ADVANCED:
            try:
                mumu.adb('shell','input','tap','55','1324');time.sleep(.3)
                mumu.adb('shell','input','tap','450','1307');time.sleep(.4)
                mumu.screenshot(session/'auto-paused.png');log.emit('app_pause_requested')
            except Exception as pause_error:print('Automatic pause failed: '+str(pause_error),file=sys.stderr)
        log.close()
        if args.preparation_test and mumu.activity()==PREPARATION:
            mumu.location(origin);mumu.wait_gps(origin);mumu.capture_settled(session/'restored.png',delay=3)
        print(f'Location/shake controller stopped. Log: {session}. An active app run must be paused or ended in the app.',flush=True)

def calibrate(mumu,output=CAMERA):
    mumu.require_preparation()
    origin=mumu.gps()
    folder=VALIDATION/time.strftime('calibration-%Y%m%d-%H%M%S')
    folder.mkdir(parents=True)
    samples=[]
    try:
        for name,point in [('base',origin),('east',offset_point(origin,24,0)),('north',offset_point(origin,0,24))]:
            mumu.require_preparation();mumu.location(point)
            fix=mumu.wait_gps(point)
            frame=mumu.capture_settled(folder/(name+'.png'),delay=4)
            samples.append((frame,fix))
            print(f'Calibration {name}: GPS ready',flush=True)
        frames=[s[0] for s in samples];gps=[s[1] for s in samples]
        camera=camera_from_samples(*frames,*gps)
        targets=[target_position(frame,fix,camera) for frame,fix in samples]
        spread=max(distance(targets[0],t) for t in targets[1:])
        if spread>8:raise ValueError(f'Target coordinate inconsistency: {spread:.1f} m. Do not use this calibration.')
        camera.update({'created':time.strftime('%Y-%m-%dT%H:%M:%S'),
                       'gps_origin':origin,'validation_target_spread_m':spread,
                       'sample_gps':gps,'target':targets[0],
                       'note':'Valid only while map zoom, rotation and resolution remain unchanged.'})
        # A diagonal move supplies an independent check of both axes.
        diag=offset_point(origin,15,15)
        mumu.require_preparation();mumu.location(diag);fix=mumu.wait_gps(diag)
        frame=mumu.capture_settled(folder/'check.png',delay=4)
        target=target_position(frame,fix,camera)
        error=distance(targets[0],target)
        if error>8:raise ValueError(f'Independent camera validation failed ({error:.1f} m).')
        camera['independent_validation_error_m']=error
        save_json(output,camera)
        print(json.dumps({'calibration':str(output),'validation_error_m':error,'target':target},ensure_ascii=False,indent=2),flush=True)
        return camera
    finally:
        # Never restore after the user enters an active run during calibration.
        if mumu.activity()=='run.xbud.android/.mvp.ui.sport.run.RunStartActivity':
            mumu.location(origin);mumu.wait_gps(origin)
            mumu.capture_settled(folder/'restored.png',delay=3)

def inspect_target(mumu,camera):
    mumu.require_preparation()
    frame=mumu.screenshot(VALIDATION/'latest-target.png')
    target=target_position(frame,mumu.gps(),camera)
    save_json(VALIDATION/'latest-target.json',target)
    return target

def load_route(path):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:
        points=[checked_point(p) for p in csv.DictReader(f)]
    if len(points)<2:raise ValueError('A WGS84 CSV route requires at least two longitude,latitude rows.')
    cumulative=[0.]
    for a,b in zip(points,points[1:]):cumulative.append(cumulative[-1]+distance(a,b))
    if cumulative[-1]<=0:raise ValueError('Route length must be positive.')
    return points,cumulative

def interpolate(points,cumulative,meters):
    meters=max(0,min(meters,cumulative[-1]));i=0
    while i<len(points)-2 and cumulative[i+1]<=meters:i+=1
    length=cumulative[i+1]-cumulative[i]
    f=(meters-cumulative[i])/length if length else 1
    return {k:points[i][k]+(points[i+1][k]-points[i][k])*f for k in ['longitude','latitude']}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--vm',type=int,default=0);p.add_argument('--serial',default='127.0.0.1:16384')
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('status')
    c=sub.add_parser('calibrate');c.add_argument('--apply',action='store_true')
    sub.add_parser('target')
    r=sub.add_parser('plan');r.add_argument('--graph',type=Path,default=GRAPH);r.add_argument('--speed',type=float,default=2.2)
    f=sub.add_parser('follow');f.add_argument('--apply',action='store_true');f.add_argument('--preparation-test',action='store_true')
    f.add_argument('--graph',type=Path,default=GRAPH);f.add_argument('--speed',type=float,default=2.2)
    f.add_argument('--camera',type=Path,default=CAMERA)
    f.add_argument('--cadence',type=int,default=60);f.add_argument('--max-meters',type=float,default=1200);f.add_argument('--max-seconds',type=float,default=900)
    z=sub.add_parser('zoom-out');z.add_argument('--apply',action='store_true')
    args=p.parse_args();VALIDATION.mkdir(exist_ok=True)
    mumu=MuMu(args.vm,args.serial)
    if args.command=='status':
        print(json.dumps({'foreground':mumu.activity(),'gps':mumu.gps(),'ui':mumu.read_ui()},ensure_ascii=False,indent=2))
    elif args.command=='zoom-out':
        if not args.apply:print('Preview: pinch to zoom out on preparation map; invalidates previous calibration.');return
        mumu.zoom_out()
        if CAMERA.exists():CAMERA.unlink()
    elif args.command=='calibrate':
        if not args.apply:print('Preview: on preparation map, move 24 m east, 24 m north and 15 m diagonally; restore start in finally.');return
        calibrate(mumu)
    elif args.command=='target':
        print(json.dumps(inspect_target(mumu,json.loads(CAMERA.read_text(encoding='utf8'))),ensure_ascii=False,indent=2))
    elif args.command in ('plan','follow'):
        if not math.isfinite(args.speed) or not .5<=args.speed<=5.2:raise ValueError('Speed must be 0.5–5.2 m/s.')
        camera=json.loads((args.camera if args.command=='follow' else CAMERA).read_text(encoding='utf8'));graph=RoadGraph(args.graph)
        if args.command=='plan' or not args.apply:plan(mumu,camera,graph,args.speed)
        else:
            if not 0<=args.cadence<=120:raise ValueError('Cadence must be 0–120 commands/minute; 60 is the verified setting.')
            if not math.isfinite(args.max_seconds) or not 0<args.max_seconds<=1800:raise ValueError('Time limit must be 1–1800 seconds.')
            if not math.isfinite(args.max_meters) or not 0<args.max_meters<=3000:raise ValueError('Distance limit must be 1–3000 m.')
            follow(mumu,camera,graph,args)

if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:print('Stopped by user. No app buttons pressed.',file=sys.stderr);sys.exit(130)
    except Exception as e:print(f'STOPPED: {e}',file=sys.stderr);sys.exit(1)

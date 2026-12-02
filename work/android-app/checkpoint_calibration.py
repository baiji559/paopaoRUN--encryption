"""Learn named targets from a paused map, with independent geometric checks."""
import json
from pathlib import Path
import numpy as np
from campus_vision import target_position, offset_point, detect_markers, east_north
from mumu_bridge import distance, checked_point
from campus_routes import RoadGraph
from vision_runner import read_checkpoint
from campus_profiles import asset_path, matches_record

OFFSETS = [(-24, 0), (-48, 0), (-24, 24)]
INDEPENDENT = (-40, 15)


def catalog(app, profile=None):
    return json.loads(asset_path(app, (profile or {}).get('catalog_asset', 'campus-catalog.json')).read_text(encoding='utf8'))


def load_points(app, data, profile):
    c = catalog(app, profile)
    profile['checkpoint_catalog'] = c['points']
    p = Path(data) / 'calibrated-checkpoints.json'
    if not p.exists():
        return
    saved = json.loads(p.read_text(encoding='utf8'))
    if not matches_record(saved, profile) or saved.get('app_version') != profile['version']:
        return
    for name, item in saved.get('points', {}).items():
        if name in c['points'] and item.get('verified_name') == name and 0 <= item.get('spread_m', 99) <= 3 and 0 <= item.get('independent_error_m', 99) <= 3:
            profile['checkpoints'][name] = checked_point(item['coordinate'])


def graph_for(app, data, profile):
    base = asset_path(app, profile.get('graph_asset', 'campus-graph.json'))
    g = json.loads(base.read_text(encoding='utf8'))
    c = catalog(app, profile)
    # Official attachment explicitly permits the field and defines this perimeter order.
    for name in c['field_order']:
        if name in profile['checkpoints']:
            g['nodes']['checkpoint_' + name] = profile['checkpoints'][name]
    for a, b in zip(c['field_order'], c['field_order'][1:] + c['field_order'][:1]):
        aa = 'checkpoint_' + a
        bb = 'checkpoint_' + b
        if aa in g['nodes'] and bb in g['nodes'] and [aa, bb] not in g['edges']:
            if distance(g['nodes'][aa], g['nodes'][bb]) > 180:
                raise RuntimeError('操场点位间距异常，不能建立路线。')
            g['edges'].append([aa, bb])
    p = Path(data) / 'calibrated-campus-graph.json'
    p.write_text(json.dumps(g, ensure_ascii=False, indent=2), encoding='utf8')
    return RoadGraph(p)


def store_point(app, data, profile, name, proof):
    if name not in catalog(app, profile)['points'] or proof['verified_name'] != name:
        raise RuntimeError('点位不在附件2清单中。')
    if not 0 <= proof['spread_m'] <= 3 or not 0 <= proof['independent_error_m'] <= 3:
        raise RuntimeError('点位校准误差过大。')
    point = checked_point(proof['coordinate'])
    if distance(point, profile['seed_wgs84']) > 800:
        raise RuntimeError('校准点位超出校园范围。')

    before = profile['checkpoints'].get(name)
    profile['checkpoints'][name] = point
    try:
        graph = graph_for(app, data, profile)
        graph.route(proof['origin'], point, max_snap=profile.get('max_road_snap_m',35))
    except BaseException:
        if before is None:
            profile['checkpoints'].pop(name, None)
        else:
            profile['checkpoints'][name] = before
        raise

    path = Path(data) / 'calibrated-checkpoints.json'
    saved = {'campus_id': profile.get('campus_id', 'shgs-jiading'), 'school': profile['school'], 'app_version': profile['version'], 'points': {}}
    if path.exists():
        old = json.loads(path.read_text(encoding='utf8'))
        if matches_record(old, profile) and old.get('app_version') == saved['app_version']:
            saved = old
    saved['points'][name] = proof
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding='utf8')
    temp.replace(path)
    return graph


def target_camera(samples):
    # Track the same named target relative to the GPS marker. Camera panning cancels
    # out, so blank grass and static GPS icons cannot dominate landmark correlation.
    marks = [detect_markers(frame) for frame, gps in samples]
    displacement = [np.array([v['target']['x'] - v['current']['x'], v['target']['y'] - v['current']['y']]) for v in marks]
    screen = np.column_stack([displacement[0] - displacement[1], displacement[0] - displacement[2]])
    world = np.column_stack([east_north(samples[0][1], samples[i][1]) for i in (1, 2)])
    if abs(np.linalg.det(world)) < 20:
        raise RuntimeError('地图校准采样不独立。')
    matrix = screen @ np.linalg.inv(world)
    singular = np.linalg.svd(matrix, compute_uv=False)
    if not np.isfinite(matrix).all() or min(singular) < .2 or max(singular) > 30 or max(singular) / min(singular) > 1.8:
        raise RuntimeError('地图缩放或旋转不稳定，不能继续。')
    return {
        'pixels_per_meter_matrix': matrix.tolist(),
        'frame_width': marks[0]['width'],
        'frame_height': marks[0]['height'],
        'method': 'same_named_target_displacement_with_independent_fourth_sample',
    }


def calibrate(m, name, profile, ocr, folder, context, wait, check_cancel, preparation=False):
    if name not in profile.get('checkpoint_catalog', {}):
        raise RuntimeError('点位不在附件2清单中：' + name)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    context()
    origin = m.gps()
    samples = []
    w, h = m.screen_size() if hasattr(m, 'screen_size') else (900, 1600)
    sx, sy = w / 900.0, h / 1600.0
    ref_loc_y = 1193 if preparation else 1324
    zoom_steps = 0
    zoom_locked = False
    pan_offsets = [(280, 0), (-280, 0), (0, 250), (0, -250), (280, 250), (-280, 250), (280, -250), (-280, -250)]

    def tap_recenter():
        m.adb('shell', 'input', 'tap', str(int(round(846 * sx))), str(int(round(ref_loc_y * sy))))
        wait(.4)

    def swipe_pan(dx, dy):
        px, py = int(round(450 * sx)), int(round(650 * sy))
        m.adb('shell', 'input', 'swipe', str(px), str(py), str(int(round(px + dx * sx))), str(int(round(py + dy * sy))), '500')

    def apply_zoom(steps):
        tap_recenter()
        for _ in range(steps):
            check_cancel()
            context()
            m.zoom_out(require_prep=preparation, delay=1.2)

    def try_frame(tag):
        nonlocal w, h, sx, sy
        frame = m.screenshot(folder / f'{tag}.png')
        if frame.size != (w, h):
            w, h = frame.size
            sx, sy = w / 900.0, h / 1600.0
        try:
            detect_markers(frame)
        except ValueError:
            return None
        value = read_checkpoint(frame, ocr, profile, folder)
        if value.get('observed_name') == name:
            return frame
        if value.get('observed_name'):
            raise RuntimeError('校准期间点位已变化，已保留暂停记录。')
        return None

    def try_default_pans(label):
        # Recenter before every candidate at default zoom so gestures never accumulate.
        for dx, dy in [(0, 0)] + pan_offsets:
            check_cancel()
            context()
            tap_recenter()
            if dx or dy:
                swipe_pan(dx, dy)
            frame = try_frame(f'{label}-{dx}-{dy}')
            if frame is not None:
                return frame
        return None

    def try_zoomed_pans(label, steps):
        for dx, dy in pan_offsets:
            check_cancel()
            context()
            swipe_pan(dx, dy)
            frame = try_frame(f'{label}-z{steps}-{dx}-{dy}')
            if frame is not None:
                return frame
            swipe_pan(-dx, -dy)
            wait(.3)
        return None

    def capture(label):
        nonlocal zoom_steps, zoom_locked
        check_cancel()
        context()
        # Preserve current map zoom (e.g. from sample-0 zoom-out or manual zoom) when already readable.
        frame = try_frame(f'{label}-cur')
        if frame is not None:
            zoom_locked = True
            return frame

        if not zoom_locked:
            zoom_candidates = (0, 1, 2, 3) if hasattr(m, 'zoom_out') else (0,)
            for steps in zoom_candidates:
                if steps == 0:
                    frame = try_default_pans(label)
                else:
                    apply_zoom(steps)
                    frame = try_frame(f'{label}-z{steps}-0-0')
                    if frame is None:
                        frame = try_zoomed_pans(label, steps)
                if frame is not None:
                    zoom_steps = steps
                    zoom_locked = True
                    return frame
        else:
            if zoom_steps == 0:
                frame = try_default_pans(label)
                if frame is not None:
                    return frame
            else:
                frame = try_zoomed_pans(label, zoom_steps)
                if frame is not None:
                    return frame
                apply_zoom(zoom_steps)
                frame = try_frame(f'{label}-z{zoom_steps}-reset')
                if frame is not None:
                    return frame
                frame = try_zoomed_pans(label, zoom_steps)
                if frame is not None:
                    return frame

        raise RuntimeError('无法同时清晰读取点位和当前位置，校准已停止。')

    try:
        for i, (east, north) in enumerate(OFFSETS):
            check_cancel()
            context()
            point = offset_point(origin, east, north)
            m.location(point)
            fix = m.wait_gps(point)
            wait(3)
            samples.append((capture('sample-' + str(i)), fix))
        camera = target_camera(samples)
        targets = [target_position(frame, gps, camera) for frame, gps in samples]
        spread = max(distance(targets[0], v) for v in targets[1:])
        if spread > 3:
            raise RuntimeError('地图校准不稳定，记录保持暂停。')
        check_cancel()
        context()
        point = offset_point(origin, *INDEPENDENT)
        m.location(point)
        fix = m.wait_gps(point)
        wait(3)
        frame = capture('independent')
        target = target_position(frame, fix, camera)
        error = distance(targets[0], target)
        if error > 3:
            raise RuntimeError('点位独立复核失败，记录保持暂停。')
        proof = {
            'verified_name': name,
            'coordinate': {k: target[k] for k in ('longitude', 'latitude')},
            'origin': origin,
            'spread_m': spread,
            'independent_error_m': error,
            'camera': camera,
            'source': str(folder),
            'verified_from': 'original_app_map',
            'sample_gps': [gps for _, gps in samples],
        }
        (folder / 'proof.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding='utf8')
        return proof
    finally:
        # Restore only while the caller still confirms the original paused/preparation context.
        context()
        m.location(origin)
        m.wait_gps(origin)
        wait(1)
        m.adb('shell', 'input', 'tap', str(int(round(846 * sx))), str(int(round(ref_loc_y * sy))))

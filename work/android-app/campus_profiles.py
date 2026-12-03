"""Campus profiles and record identity. Never infer GPS from a replay image."""
import copy
import json
from pathlib import Path

LEGACY_CAMPUS = 'shgs-jiading'

def registry(app):
    return json.loads((Path(app) / 'assets/campuses.json').read_text(encoding='utf8'))

def asset_path(app, relative):
    base = (Path(app) / 'assets').resolve()
    path = (base / relative).resolve()
    if not path.is_relative_to(base):
        raise ValueError('校区配置路径超出 assets 目录。')
    return path

def load_profile(app, campus_id=LEGACY_CAMPUS):
    entries = registry(app)['campuses']
    entry = next((item for item in entries if item['id'] == campus_id), None)
    if entry is None:
        raise ValueError('未知校区，请重新选择。')
    profile = json.loads(asset_path(app, entry['profile']).read_text(encoding='utf8'))
    profile.update(campus_id=campus_id, display_name=entry['name'], catalog_asset=entry['catalog'], graph_asset=entry['graph'])
    profile.setdefault('required_checkpoints', 5)
    profile.setdefault('route_ready', campus_id == LEGACY_CAMPUS)
    if campus_id == LEGACY_CAMPUS:
        profile.setdefault('distance_loop', ['操场1', '操场5', '操场4'])
        profile.setdefault('rules_summary', '至少 1 公里 · 配速 3–10 分/公里 · 步频 40–300 步/分钟')
    return profile

def matches_record(record, profile):
    # Missing identity belongs exclusively to legacy Jiading data.
    identity = record.get('campus_id')
    if identity is None:
        return profile.get('campus_id', LEGACY_CAMPUS) == LEGACY_CAMPUS and record.get('school', profile['school']) == profile['school']
    return identity == profile.get('campus_id', LEGACY_CAMPUS) and record.get('school', profile['school']) == profile['school']

def record_dir(data, campus_id):
    return Path(data) if campus_id == LEGACY_CAMPUS else Path(data) / 'campuses' / campus_id

def selected_campus(app, data):
    selection = Path(data) / 'selected-campus.json'
    if selection.exists():
        identity = json.loads(selection.read_text(encoding='utf8'))['campus_id']
        load_profile(app, identity)  # Reject invalid or tampered identities.
        return identity
    # Existing installations retain their original profile and paused history.
    if any((Path(data) / name).exists() for name in ('state.json', 'active-run.json', 'last-result.json', 'pending-result.json')):
        return LEGACY_CAMPUS
    return registry(app)['default']

def require_route(profile):
    if not profile.get('route_ready'):
        raise RuntimeError(profile.get('setup_message') or '校区路线尚未校准，不能开始。')
    if not profile.get('seed_wgs84') or not profile.get('distance_loop'):
        raise RuntimeError('校区起点或补足里程路线缺失，不能开始。')
    return profile

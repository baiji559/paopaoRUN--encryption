"""Loopback-only bridge for the MuMu APK. No remote shell endpoints."""
import argparse, json, os, secrets, subprocess, sys, threading, time, traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from campus_profiles import registry, load_profile, record_dir, selected_campus, matches_record

APP_VERSION = '1.3.7'


def resolve_app_dir():
    p = Path(__file__).resolve()
    for parent in p.parents:
        if parent.suffix == '.pyz' or parent.is_file():
            return parent.parent
    return p.parent


APP = resolve_app_dir()
parser = argparse.ArgumentParser()
parser.add_argument('--root', default=r'E:\AndroidLab\Xiaobudian')
parser.add_argument('--data', required=True)
parser.add_argument('--mumu', default='')
parser.add_argument('--port', type=int, default=38261)


class Bridge:
    def __init__(self, root, data, app=APP, mumu_root=None, auth_enforced=None):
        self.root = Path(root)
        self.data = Path(data)
        self.app = Path(app)
        self.data.mkdir(parents=True, exist_ok=True)
        resolved_mumu = str(mumu_root or '').strip()
        if not resolved_mumu:
            cfg_file = self.data / 'config.json'
            if cfg_file.exists():
                try:
                    resolved_mumu = str(json.loads(cfg_file.read_text(encoding='utf8')).get('mumu_root', '')).strip()
                except Exception:
                    resolved_mumu = ''
        if not resolved_mumu:
            resolved_mumu = os.environ.get('XBUD_MUMU_ROOT', '').strip() or str(self.root / 'MuMu')
        self.mumu_root = Path(resolved_mumu)
        temp_dir = self.root / 'temp'
        temp_dir.mkdir(parents=True, exist_ok=True)
        os.environ.update(
            XBUD_TASK_ROOT=str(self.root),
            XBUD_LAB_DIR=str(self.data / 'core-data'),
            XBUD_MUMU_ROOT=str(self.mumu_root),
            TEMP=str(temp_dir),
            TMP=str(temp_dir),
            PYTHONIOENCODING='utf-8',
        )
        (self.data / 'core-data/validation').mkdir(parents=True, exist_ok=True)
        core_dir = self.app / 'core'
        if core_dir.is_dir() and str(core_dir) not in sys.path:
            sys.path.insert(0, str(core_dir))
        pyz_path = self.app / 'app.pyz'
        if pyz_path.is_file() and str(pyz_path) not in sys.path:
            sys.path.insert(0, str(pyz_path))
        if str(self.app) not in sys.path:
            sys.path.insert(0, str(self.app))
        from mumu_bridge import MuMu
        import auth_core
        self.port = 38261
        self.m = MuMu(mumu_root=self.mumu_root)
        self.auth_core = auth_core
        self.lock = threading.RLock()
        self.thread = None
        self.cancel = threading.Event()
        self.runner = None
        self.last_client = time.monotonic()
        self.auth_enforced = auth_core.has_bundled_secret() if auth_enforced is None else bool(auth_enforced)
        self._auth_cache = None
        self._auth_cache_at = 0.0

        config = self.data / 'connection.json'
        if config.exists():
            self.token = json.loads(config.read_text(encoding='utf8'))['token']
        else:
            self.token = secrets.token_hex(24)
            config.write_text(json.dumps({'token': self.token, 'port': 38261}), encoding='utf8')
        self.campus_id = selected_campus(self.app, self.data)
        self.profile = load_profile(self.app, self.campus_id)
        self.record_data = record_dir(self.data, self.campus_id)
        self.record_data.mkdir(parents=True, exist_ok=True)
        self.state = {
            'phase': 'idle',
            'title': '等待开始',
            'detail': '环境将自动检查。',
            'progress': 0,
            'school': self.profile['school'],
            'campus_id': self.campus_id,
            'logs': [],
            'background': '电脑后台已连接',
        }
        self.previous_state = None
        state_file = self.record_data / 'state.json'
        if state_file.exists() and datetime.fromtimestamp(state_file.stat().st_mtime).date() == datetime.now().date():
            try:
                self.previous_state = json.loads(state_file.read_text(encoding='utf8'))
            except (ValueError, OSError):
                pass
        self.load_result()
        self.load_paused_state()

    def _auth_status(self, force=False):
        if not self.auth_enforced:
            return {'authorized': True, 'remaining_days': 31, 'expires_utc': 0, 'reason': 'disabled'}
        now = time.monotonic()
        if not force and self._auth_cache is not None and (now - self._auth_cache_at) < 10.0:
            return self._auth_cache
        try:
            status = self.auth_core.get_status(self.data)
            if 'authorized' not in status:
                status = {'authorized': False, 'remaining_days': 0, 'expires_utc': 0, 'reason': 'invalid_response'}
        except Exception:
            status = {'authorized': False, 'remaining_days': 0, 'expires_utc': 0, 'reason': 'auth_check_error'}
        self._auth_cache = status
        self._auth_cache_at = now
        return status

    def unlock(self, code):
        with self.lock:
            if not self.auth_enforced:
                return {'unlocked': True, 'remaining_days': 31, 'expires_utc': 0}
            clean = str(code or '').strip()
            res = self.auth_core.verify_and_activate(self.data, clean)
            if not res.get('verified'):
                raise ValueError(res.get('error') or '授权验证码无效或已过期，请联系管理员获取最新 6 位授权验证码。')
            self._auth_cache = None
            self._auth_status(force=True)
            if not (self.thread and self.thread.is_alive()):
                self.load_result()
                self.load_paused_state()
                self.update(detail=f'动态码验证成功，授权有效期 {res.get("remaining_days", 31)} 天。')
            return {
                'unlocked': True,
                'remaining_days': int(res.get('remaining_days', 31)),
                'expires_utc': int(res.get('expires_utc', 0)),
            }

    def load_paused_state(self):
        # Startup writes state in load_result, so the prior snapshot is captured before it.
        saved = getattr(self, 'previous_state', None)
        if saved and matches_record(saved, self.profile) and saved.get('phase') in ('error', 'paused') and saved.get('action') == 'open-app' and not (self.record_data / 'pending-result.json').exists():
            self.update(**saved)

    def load_result(self):
        pending = self.record_data / 'pending-result.json'
        if pending.exists():
            value = json.loads(pending.read_text(encoding='utf8'))
            self.update(
                phase='needs_review',
                title='上次记录待核对',
                detail='可打开小步点核对；也可保留待核对信息并再跑一次。',
                metrics=value.get('metrics'),
                passed=self.profile['required_checkpoints'] if value.get('status') == 'awaiting_save_confirmation' else 0,
                progress=100,
                action='open-app',
            )
            return
        f = self.record_data / 'last-result.json'
        if f.exists():
            result = json.loads(f.read_text(encoding='utf8'))
            if not matches_record(result, self.profile):
                return
            self.state['result'] = result
            if result.get('date') == datetime.now().date().isoformat():
                self.update(
                    phase='completed',
                    title='上次运行已完成',
                    detail='可点击再跑一次；有效次数以小步点实际记录为准。',
                    progress=100,
                    metrics=result.get('metrics'),
                    passed=self.profile['required_checkpoints'],
                    action='run',
                )
            else:
                self.update(
                    phase='ready',
                    title='等待开始今日任务',
                    detail='上次完成日期：' + str(result.get('date', '未知')) + '。开始前会重新检查环境。',
                    progress=0,
                    metrics=None,
                    passed=0,
                    action='run',
                )

    def update(self, **values):
        with self.lock:
            self.state.update(values)
            self.state.update(campus_id=self.campus_id, school=self.profile['school'])
            if self.state.get('phase') in ('paused', 'error') and self.state.get('action') == 'open-app':
                self.previous_state = json.loads(json.dumps(self.state))
            if values.get('detail'):
                self.state['logs'] = (self.state['logs'] + [datetime.now().strftime('%H:%M:%S') + ' ' + values['detail']])[-70:]
            (self.record_data / 'state.json').write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding='utf8')

    def snapshot(self):
        with self.lock:
            value = json.loads(json.dumps(self.state))
            value.update(campus_id=self.campus_id, school=self.profile['display_name'], required_checkpoints=self.profile['required_checkpoints'], profile_ready=self.profile['route_ready'], rules_summary=self.profile['rules_summary'], setup_message=self.profile.get('setup_message',''), can_select_campus=not bool(self.thread and self.thread.is_alive()))
            value['campuses'] = [{'id':e['id'], 'name':e['name'], 'ready':load_profile(self.app,e['id'])['route_ready']} for e in registry(self.app)['campuses']]
            if not self.profile['route_ready'] and value.get('phase') in ('idle','ready'):
                value.update(phase='setup_required', title='北校区路线待校准', detail=self.profile['setup_message'], progress=0)
            auth = self._auth_status()
            authorized = bool(auth.get('authorized'))
            value['auth_required'] = not authorized
            value['auth_remaining_days'] = int(auth.get('remaining_days', 0))
            value['auth_expires_utc'] = int(auth.get('expires_utc', 0))
            value['auth_reason'] = auth.get('reason', '')
            if not authorized and not (self.thread and self.thread.is_alive()):
                value['phase'] = 'locked'
                value['title'] = '需要动态码解锁'
                value['detail'] = '31 天授权已到期或尚未激活，请输入管理员提供的 6 位授权验证码。'
                value['can_resume'] = False
                value['can_rerun'] = False
            else:
                value['can_resume'] = self.can_resume()
                value['can_rerun'] = self.state.get('phase') in ('completed', 'needs_review') and not (self.thread and self.thread.is_alive())
            return value

    def can_resume(self):
        return bool(
            self.state.get('phase') in ('paused', 'error')
            and self.state.get('action') == 'open-app'
            and self.state.get('metrics')
            and self.state.get('resume_allowed', True)
            and not (self.record_data / 'pending-result.json').exists()
            and not (self.thread and self.thread.is_alive())
        )

    def environment(self):
        if not self.m.cli_exe.exists():
            raise RuntimeError(f'未找到 MuMu 模拟器（当前路径：{self.mumu_root}），请重新运行一键部署程序选择 MuMu 目录。')
        self.m.ensure_connected()
        self.m.adb('get-state')
        for pkg, asset in [('run.xbud.android', 'xiaobudian.apk'), ('local.xbud.uireader', 'ui-reader.apk')]:
            installed = self.m.adb('shell', 'pm', 'path', pkg).decode('utf8', 'replace').startswith('package:')
            needs_update = not installed
            if pkg == 'local.xbud.uireader' and installed:
                info = self.m.adb('shell', 'dumpsys', 'package', pkg).decode('utf8', 'replace')
                needs_update = 'versionCode=2 ' not in info
            if needs_update:
                self.update(detail='正在安装 ' + ('小步点原版' if pkg.startswith('run.') else '本地读数组件') + '。')
                result = self.m.adb('install', '-r', str(self.app / 'assets' / asset), timeout=120).decode('utf8', 'replace')
                if 'Success' not in result:
                    raise RuntimeError('安装失败：' + result[-300:])
        self.m.grant_permissions('run.xbud.android', (
            'android.permission.ACCESS_FINE_LOCATION',
            'android.permission.ACCESS_COARSE_LOCATION',
            'android.permission.ACCESS_BACKGROUND_LOCATION',
            'android.permission.ACTIVITY_RECOGNITION',
            'android.permission.POST_NOTIFICATIONS',
            'android.permission.READ_PHONE_STATE',
        ))
        self.reverse(self.port)
        from vision_runner import OCR
        ocr = OCR(self.app / 'ocr_worker.ps1')
        try:
            ocr.read(self.app / 'assets/ocr-check.png')
        finally:
            ocr.close()
        return {'python': True, 'mumu': True, 'app': True, 'reader': True, 'ocr': True}

    def check(self):
        with self.lock:
            return self._check()

    def _check(self):
        if not self._auth_status(force=True).get('authorized'):
            return False
        if self.thread and self.thread.is_alive():
            return False

        def work():
            try:
                self.update(phase='checking', title='正在准备环境', detail='检查运行时、MuMu 和小步点组件。', progress=15)
                env = self.environment()
                self.update(environment=env, phase='ready', title='环境已就绪', detail='可以在 MuMu 内开始任务。', progress=100, action='run')
                if self.previous_state and 'RunAdvancedActivity' not in self.m.adb('shell', 'dumpsys', 'activity', 'activities').decode('utf8', 'replace'):
                    self.previous_state = None
                self.load_result()
                self.load_paused_state()
            except Exception as e:
                self.update(phase='error', title='环境需要处理', detail=str(e), progress=0)

        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()
        return True

    def start(self, force=False, resume=False, automatic=False, new_attempt=False):
        with self.lock:
            return self._start(force, resume, automatic, new_attempt)

    def _start(self, force=False, resume=False, automatic=False, new_attempt=False):
        if not self._auth_status(force=True).get('authorized'):
            return {'started': False, 'reason': 'auth_required'}
        if self.thread and self.thread.is_alive():
            return {'started': False, 'reason': 'busy'}
        if not self.profile['route_ready']:
            self.update(phase='setup_required', title='校区路线待校准', detail=self.profile.get('setup_message','请先配置当前校区路线。'), action='run')
            return {'started': False, 'reason': 'campus_setup_required'}
        if (self.record_data / 'pending-result.json').exists():
            if resume or automatic or not new_attempt:
                self.load_result()
                return {'started': False, 'reason': 'pending_result'}
            if 'RunAdvancedActivity' in self.m.adb('shell', 'dumpsys', 'activity', 'activities').decode('utf8', 'replace'):
                self.update(phase='needs_review', title='原版仍有运动记录', detail='请先在小步点处理原记录，再点击再跑一次。', action='open-app')
                return {'started': False, 'reason': 'existing_record'}
            self.archive_pending()
        result = self.state.get('result')
        if automatic and not resume and self.state.get('phase') == 'completed' and result and result.get('date') == datetime.now().date().isoformat():
            self.load_result()
            return {'started': False, 'reason': 'repeat_requires_click'}
        if not resume and self.state.get('phase') in ('paused', 'error') and self.state.get('action') == 'open-app' and self.state.get('metrics'):
            return {'started': False, 'reason': 'resume_requires_click' if self.can_resume() else 'existing_record_needs_review'}
        if resume and not self.can_resume():
            return {'started': False, 'reason': 'no_paused_record'}
        saved = {**self.snapshot(), 'school': self.profile['school']} if resume else None
        if resume:
            context = self.record_data / 'active-run.json'
            if context.exists():
                record = json.loads(context.read_text(encoding='utf8'))
                if not matches_record(record, self.profile):
                    return {'started': False, 'reason': 'record_context_mismatch'}
                saved = {**saved, **record, 'metrics': saved.get('metrics') or record.get('metrics')}
        self.cancel.clear()

        def work():
            from runner_engine import Runner
            try:
                self.update(
                    phase='checking',
                    title='正在检查环境',
                    detail='准备恢复原记录。' if resume else '准备本次任务。',
                    progress=self.state.get('progress', 5) if resume else 5,
                    action='open-app' if resume else 'run',
                    metrics=self.state.get('metrics') if resume else None,
                    passed=self.state.get('passed', 0) if resume else 0,
                    resume_allowed=bool(resume),
                )
                env = self.environment()
                self.update(environment=env)
                self.runner = Runner(self.app, self.record_data, self.update, self.cancel, self.campus_id)
                self.runner.m = self.m
                self.runner.resume_state = saved
                self.runner.run()
            except InterruptedError:
                self.update(
                    phase='paused',
                    title='任务已暂停',
                    detail='已停止移动和计步，可点击继续当前记录。',
                    action='open-app',
                    resume_allowed=bool((self.runner and self.runner.start_requested) or (resume and saved)),
                )
            except BaseException as e:
                has_record = bool(self.runner and self.runner.start_requested)
                self.update(
                    phase='error',
                    title='已暂停并保留记录' if has_record else ('无法继续原记录' if resume else '暂时无法开始'),
                    detail=str(e),
                    action='open-app' if resume or has_record or '登录' in str(e) else 'run',
                    resume_allowed=has_record,
                )
                with (self.record_data / 'error.log').open('a', encoding='utf8') as f:
                    f.write(traceback.format_exc() + '\n')
            finally:
                self.runner = None

        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()
        return {'started': True}

    def archive_pending(self):
        folder = self.record_data / 'unverified-runs' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        folder.mkdir(parents=True, exist_ok=False)
        for name in ('pending-result.json', 'active-run.json'):
            path = self.record_data / name
            if path.exists():
                (folder / name).write_bytes(path.read_bytes())
        (folder / 'review.json').write_text(
            json.dumps({'status': 'unverified', 'reason': 'user_requested_separate_new_attempt', 'not_marked_as_successful': True}, ensure_ascii=False, indent=2),
            encoding='utf8',
        )
        (self.record_data / 'pending-result.json').unlink()
        (self.record_data / 'active-run.json').unlink(missing_ok=True)
        self.previous_state = None
        self.update(phase='ready', title='准备另一次运行', detail='旧记录待核对信息已保留，开始单独的新记录。', metrics=None, passed=0, action='run', unverified_record_archive=str(folder))

    def select_campus(self, campus_id):
        with self.lock:
            profile = load_profile(self.app, str(campus_id))
            if self.thread and self.thread.is_alive():
                raise ValueError('任务或环境检查正在进行，请暂停后切换校区。')
            if campus_id == self.campus_id:
                return self.snapshot()
            # Protect paused runs even when their school is not currently selected.
            records = [self.data / 'active-run.json', *self.data.glob('campuses/*/active-run.json')]
            try:
                activity = self.m.adb('shell', 'dumpsys', 'activity', 'activities').decode('utf8', 'replace')
            except Exception:
                if any(p.exists() for p in records):
                    raise ValueError('无法核对原记录，请连接 MuMu 并处理原记录后切换校区。')
                activity = ''
            if 'RunAdvancedActivity' in activity:
                raise ValueError('小步点仍有运动记录，请先处理原记录，再切换校区。')
            target = record_dir(self.data, campus_id)
            target.mkdir(parents=True, exist_ok=True)
            selection = self.data / 'selected-campus.json'
            temp = selection.with_suffix('.tmp')
            payload = json.dumps({'campus_id': campus_id}, ensure_ascii=False)
            try:
                temp.write_text(payload, encoding='utf8')
                try:
                    temp.replace(selection)
                except OSError:
                    selection.write_text(payload, encoding='utf8')
            finally:
                try:
                    if temp.exists():
                        temp.unlink()
                except OSError:
                    pass
            self.campus_id = campus_id
            self.profile = profile
            self.record_data = target
            self.previous_state = None
            self.state = {'phase': 'idle', 'title': '已切换校区', 'detail': profile['rules_summary'], 'progress': 0, 'passed': 0, 'metrics': None, 'logs': [], 'action': 'run', 'school': profile['school'], 'campus_id': campus_id, 'background': '电脑后台已连接'}
            state_file = target / 'state.json'
            if state_file.exists():
                saved = json.loads(state_file.read_text(encoding='utf8'))
                if matches_record(saved, profile):
                    self.previous_state = saved
            self.load_result()
            self.load_paused_state()
            self.update(detail=profile.get('setup_message') or profile['rules_summary'])
            return self.snapshot()

    def stop(self):
        self.cancel.set()
        if self.runner and self.runner.motion:
            self.runner.motion.stop.set()
        self.update(detail='正在停止移动并暂停原版运动。')

    def reverse(self, port):
        try:
            self.m.ensure_connected()
            self.m.adb('reverse', 'tcp:' + str(port), 'tcp:' + str(port), timeout=4)
        except Exception:
            pass


def make_handler(bridge):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, status, data):
            raw = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def authorized(self):
            ok = secrets.compare_digest(self.headers.get('X-Xbud-Token', ''), bridge.token)
            if ok:
                bridge.last_client = time.monotonic()
            return ok

        def do_GET(self):
            if self.path == '/health':
                self.send(200, {'app': 'xbud-local-bridge', 'version': APP_VERSION})
                return
            if not self.authorized():
                self.send(401, {'error': '连接凭据无效，请重新运行环境配置。'})
                return
            if self.path == '/state':
                self.send(200, bridge.snapshot())
            else:
                self.send(404, {'error': 'Not found'})

        def do_POST(self):
            if not self.authorized():
                self.send(401, {'error': 'Unauthorized'})
                return
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if not 0 <= size <= 8192:
                    raise ValueError('Request too large')
                data = json.loads(self.rfile.read(size) or b'{}')
                if self.path == '/check':
                    self.send(200, {'checking': bridge.check()})
                elif self.path == '/start':
                    self.send(200, bridge.start(force=data.get('force') is True, automatic=data.get('automatic') is True, new_attempt=data.get('new_attempt') is True))
                elif self.path == '/resume':
                    self.send(200, bridge.start(resume=True))
                elif self.path == '/stop':
                    bridge.stop()
                    self.send(200, {'stopping': True})
                elif self.path == '/open-app':
                    bridge.m.adb('shell', 'am', 'start', '-n', 'run.xbud.android/run.xbud.android.mvp.ui.other.SplashActivity')
                    self.send(200, {'opened': True})
                elif self.path == '/campus':
                    self.send(200, bridge.select_campus(data.get('campus_id', '')))
                elif self.path == '/unlock':
                    self.send(200, bridge.unlock(data.get('code', '')))
                else:
                    self.send(404, {'error': 'Not found'})
            except Exception as e:
                self.send(400, {'error': str(e)})

    return Handler


def main():
    args = parser.parse_args()
    bridge = Bridge(args.root, args.data, mumu_root=args.mumu)
    bridge.port = args.port
    server = ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(bridge))
    (Path(args.data) / 'bridge.pid').write_text(str(os.getpid()))

    def maintain():
        while True:
            bridge.reverse(args.port)
            if bridge.runner and time.monotonic() - bridge.last_client > 30:
                bridge.stop()
            time.sleep(10)

    threading.Thread(target=maintain, daemon=True).start()
    server.serve_forever()


if __name__ == '__main__':
    main()

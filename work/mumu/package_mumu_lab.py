from pathlib import Path
import json,zipfile,hashlib

root=Path(__file__).resolve().parents[2]
lab=Path(__file__).resolve().parent
status_path=lab/'validation/compatibility-status.json'
status=json.loads(status_path.read_text(encoding='utf-8-sig'))
status['isolated_sensor_test']['original_app_runtime_steps_verified']=True
status['original_casual_test']={
    'authorized_mode':'casual run, discard at end',
    'input_route_meters':49.48,
    'planned_replay_seconds':19.79,
    'accepted_location_commands':11,
    'accepted_shake_commands':20,
    'client_display_distance_km':0.04,
    'nonzero_client_cadence_observed':True,
    'exact_step_count_directly_observed':False,
    'paused_duration_including_stationary_ui_work':'00:02:50',
    'record_ended':True,
    'discard_evidence':'App reported distance too short to save; end selected; returned to MainActivity',
    'credit_run_count_before':3,
    'credit_run_count_after':3,
    'credit_run_started':False,
    'credit_result_submission_tested':False,
}
status['coordinate_input']={
    'script_default':'WGS84',
    'also_accepts':['GCJ02','BD09'],
    'mumu_cli_empirical_datum':'BD09',
    'script_converts_before_sending':True,
    'public_poi_source':'https://www.amap.com/place/B00156GJAR',
    'gps_comparison_error_approx_meters':1.5,
}
status['observed_screen']='MainActivity; casual test ended and discarded; credit run count unchanged'
status_path.write_text(json.dumps(status,ensure_ascii=False,indent=2),encoding='utf-8')

files=[
    lab/'MuMu定位测试.ps1',lab/'MuMu坐标转换.ps1',lab/'public-location-test.csv',lab/'casual-test-route.csv',
    lab/'定位测试说明.txt',lab/'build_sensor_lab.py',lab/'sensor-lab/source-metadata.json',
    status_path,lab/'validation/原版休闲跑短测结论.txt',root/'outputs/MuMu-传感器测试-v1.0.apk',
]
files.extend((lab/'sensor-lab/src').rglob('*.java'))
dest=root/'outputs/MuMu-本地运动测试工具-v0.2.zip'
with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED) as z:
    for p in files:z.write(p,p.relative_to(root).as_posix())
    z.writestr('使用入口.txt',
        '本工具用于这台电脑已安装的 MuMu。所有文件保留 E 盘目录结构。\n'
        '已有工作目录：E:\\AndroidLab\\Xiaobudian\\work\\mumu\n'
        '先阅读 work/mumu/定位测试说明.txt 和 validation/原版休闲跑短测结论.txt。\n'
        '默认只预览；-Apply 才向模拟器发送位置或摇动事件。\n'
        '脚本不点击开始/结束，不提交成绩，不包含账号凭据、签名私钥或原版小步点 APK。\n'
        '请将 MuMu定位测试.ps1 和 MuMu坐标转换.ps1 放在一起使用。\n')
with zipfile.ZipFile(dest) as z:
    assert z.testzip() is None
    assert not any(n.endswith(('.pk8','.der')) for n in z.namelist())
print(dest)
print('bytes',dest.stat().st_size,'sha256',hashlib.sha256(dest.read_bytes()).hexdigest())

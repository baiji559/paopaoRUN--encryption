# 校园跑助手 v1.3.7 源码（双校区＋控制台版）

小步点跑步脚本，现已适配“上海工商职业技术学院（嘉定校区）”和“上海现代化工职业学院（北校区-操场）”

##### 使用教程：
先在电脑下载mumu模拟器并打开安卓15虚拟机，运行安装程序（一般来说会自动识别位置）然后进行安装，安装完成打开虚拟机，在虚拟机里面下载小步点并登录，运行虚拟机里面的助手（绿色图标）点击检查并运行等待运行完成
！目前只有windows版本！

基于最新（截至26年12月2日）多校区源码（保留「上海现代化工职业学院 · 北校区」与「上海工商职业技术学院 · 嘉定校区」双校区适配、`31` 天进程内 TOTP/DPAPI 授权与远距离点位缩小校准），新增 MuMu 12 动态实例/ADB 端口自动识别与 `device offline` / `not found` 自动重连恢复（v1.3.7），并配套桌面端 `校园跑` 控制面板（`Setup.cs`）。

北校区五个目标名称和坐标已接入：田径场司令台、田径场锤炼意志、田径场5号点、篮球架、田径场旗杆处。每个点均在原版小步点跑前准备地图中完成三采样和第四组独立复核；此次没有开始新运动或提交成绩。实际下一目标以原应用显示为准，不把图片中的顺序写死。

操场左右两侧的GCJ-02坐标仅作为测绘参照，未当成第1、2个目标点。坐标转换到WGS84后结合卫星图50米比例尺检查，沿照片中的跑道生成闭合路线，约420.98米一圈。目标点坐标另从原版地图校准；几何复核误差不代表手机GPS的绝对精度。

## 规则和使用

最低里程2公里；配速3分30秒–10分/公里；步频50–300步/分钟，包含边界。自动结束目标预留到2.10公里。学校允许运动时段尚未提供，因此没有套用嘉定的06:00–22:00。

通过一键安装器同时更新电脑后台与APK，在应用首页“选择学校与校区”中选择北校区。旧数据继续保留原来所选校区，升级不会改写旧记录。已有运动记录时禁止切换校区。新安装默认北校区。

最终是否达标及有效次数由原版小步点确认，保留原有“原应用明确合格提示＋首页次数增加”的结束检查。当前完成的是原地图准备页校准、构建和离线回归；没有验证一条新校园跑记录。

## 源码结构

- work/android-app/assets/campuses.json：校区索引。
- work/android-app/assets/campuses/shmcvc-north：规则、五点坐标、跑道图及独立复核证据。
- work/android-app/campus_profiles.py：校区选择与记录隔离。
- work/android-app/runner_engine.py、checkpoint_calibration.py、vision_runner.py：流程、几何校准和识别。
- work/android-app/north_survey.py、seed_north_profile.py：可复现的GCJ-02转换与跑道生成。
- work/android-app/calibrate_north_preparation.py：有界的准备页校准工具，始终不点击开始按钮。
- work/android-app/testdata/north：用户提供的五张点位截图，用于识别回归。
- work/android-app/auth_core.py、AuthCore.cs、Setup.cs：原有31天动态码授权、五步部署向导及桌面「校园跑」控制面板（学校下拉选择、开始/暂停/继续、实时日志）。
- work/android-app/codec_tool.py、加密与解密方法说明.md：无源码字节码打包、解包还原与 DPAPI/TOTP 工具及完整说明。
- work/mumu：MuMu桥接、道路和图像算法。
- SOURCE_MANIFEST.json：源码逐文件字节数和SHA-256清单。

## 构建和验证

Windows10/11 x64、Python3.12（numpy==2.3.5、pillow==13.0.0）、Windows简体中文OCR、Java11+、Android build-tools/36.0.0及platforms/android-37.0、ECJ3.26.0、.NET Framework csc.exe。使用英文构建路径；所有构建缓存与输出均在E盘。

源码ZIP不包含TOTP管理员密钥、私有签名密钥、账号或运行记录，以及大型外部工具链。沿用原授权时，在本机复用原源码包的 work/android-app/build/totp_secret.json；不要重新生成原有密钥。构建脚本会生成绑定原密钥的字节码后台。

```powershell
python work/android-app/validate_release.py
python work/android-app/seed_north_profile.py
python work/android-app/build_app.py
python work/android-app/build_bundle.py
```

最新检查结果见交付目录 validation-v1.3.6.json。历史10项截图回放所需素材未随原始源码提供，未执行。此次新增的北校区五张原始点位截图已完成回放检查。v1.3.5的预配置说明和更早发布资料仅保留作历史参考。

from pathlib import Path
import os, subprocess, zipfile

root = Path(__file__).resolve().parents[2]
app = Path(__file__).parent
stage = app / 'build'
stage.mkdir(exist_ok=True)
(root / 'outputs').mkdir(parents=True, exist_ok=True)
(root / 'temp').mkdir(parents=True, exist_ok=True)

ref_root = Path(r'E:\AndroidLab\Xiaobudian')
java = Path(r'C:\Program Files\Common Files\Oracle\Java\javapath\java.exe')
sdk = ref_root / 'toolchain/android-sdk'
bt = sdk / 'build-tools/36.0.0'
android = sdk / 'platforms/android-37.0/android.jar'
ecj = ref_root / 'work/tools/ecj-3.26.0.jar'
sign_key = ref_root / 'work/diagnostic/build/diagnostic.pk8'
sign_cert = ref_root / 'work/diagnostic/build/diagnostic.der'

res = stage / 'res'
(res / 'xml').mkdir(parents=True, exist_ok=True)
(res / 'drawable').mkdir(exist_ok=True)
(res / 'values').mkdir(exist_ok=True)
(res / 'xml/network.xml').write_text('''<network-security-config><base-config cleartextTrafficPermitted="false"/><domain-config cleartextTrafficPermitted="true"><domain includeSubdomains="false">127.0.0.1</domain></domain-config></network-security-config>''')
(res / 'drawable/icon.xml').write_text('''<vector xmlns:android="http://schemas.android.com/apk/res/android" android:width="48dp" android:height="48dp" android:viewportWidth="96" android:viewportHeight="96"><path android:fillColor="#006B4F" android:pathData="M0,0h96v96h-96z"/><path android:strokeColor="#FFFFFF" android:strokeWidth="7" android:strokeLineCap="round" android:strokeLineJoin="round" android:fillColor="#00000000" android:pathData="M24,70L24,30L70,30L70,65L49,65"/><path android:fillColor="#FFFFFF" android:pathData="M49,53L65,65L49,77Z"/></vector>''')
(res / 'values/styles.xml').write_text('''<resources><style name="AppTheme" parent="android:style/Theme.Material.Light.NoActionBar"><item name="android:fontFamily">sans</item><item name="android:colorAccent">#006B4F</item><item name="android:windowActionModeOverlay">true</item><item name="android:windowLightStatusBar">true</item><item name="android:windowLightNavigationBar">true</item><item name="android:windowLayoutInDisplayCutoutMode">shortEdges</item></style></resources>''')
night = res.parent / 'res/values-night'
night.mkdir(exist_ok=True)
(night / 'styles.xml').write_text('''<resources><style name="AppTheme" parent="android:style/Theme.Material.NoActionBar"><item name="android:fontFamily">sans</item><item name="android:colorAccent">#77D9B3</item><item name="android:windowLightStatusBar">false</item><item name="android:windowLightNavigationBar">false</item></style></resources>''')

manifest = stage / 'AndroidManifest.xml'
manifest.write_text('''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="local.xbud.runner" android:versionCode="10307" android:versionName="1.3.7"><uses-sdk android:minSdkVersion="26" android:targetSdkVersion="35"/><uses-permission android:name="android.permission.INTERNET"/><uses-permission android:name="android.permission.FOREGROUND_SERVICE"/><uses-permission android:name="android.permission.FOREGROUND_SERVICE_DATA_SYNC"/><uses-permission android:name="android.permission.POST_NOTIFICATIONS"/><application android:label="校园跑助手" android:icon="@drawable/icon" android:theme="@style/AppTheme" android:allowBackup="false" android:networkSecurityConfig="@xml/network"><activity android:name=".MainActivity" android:exported="true" android:launchMode="singleTask" android:screenOrientation="portrait"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity><service android:name=".RunService" android:exported="false" android:foregroundServiceType="dataSync"/></application></manifest>''', encoding='utf8')

os.environ['TEMP'] = os.environ['TMP'] = str(root / 'temp')


def run(args, name):
    p = subprocess.run([str(a) for a in args], capture_output=True)
    (stage / (name + '.log')).write_bytes(p.stdout + p.stderr)
    if p.returncode:
        raise RuntimeError(name + ': ' + (p.stdout + p.stderr).decode('utf8', 'replace')[-2500:])
    print(name, 'OK', flush=True)


classes = stage / 'classes'
classes.mkdir(exist_ok=True)
dex = stage / 'dex'
dex.mkdir(exist_ok=True)
jvm = [java, '-Xmx384m', '-Djava.io.tmpdir=' + str(root / 'temp')]
run([bt / 'aapt2.exe', 'compile', '--dir', res, '-o', stage / 'res.zip'], 'resources')
run([bt / 'aapt2.exe', 'link', '-o', stage / 'base.apk', '-I', android, '--manifest', manifest, '--java', stage / 'generated', stage / 'res.zip'], 'manifest')
run([*jvm, '-cp', ecj, 'org.eclipse.jdt.internal.compiler.batch.Main', '-source', '1.8', '-target', '1.8', '-encoding', 'UTF-8', '-bootclasspath', str(android) + ';' + str(bt / 'core-lambda-stubs.jar'), '-d', classes, *list((app / 'src').rglob('*.java')), *list((stage / 'generated').rglob('*.java'))], 'compile')
run([*jvm, '-cp', bt / 'lib/d8.jar', 'com.android.tools.r8.D8', '--lib', android, '--min-api', '26', '--output', dex, *classes.rglob('*.class')], 'dex')
with zipfile.ZipFile(stage / 'base.apk') as z, zipfile.ZipFile(stage / 'unsigned.apk', 'w', zipfile.ZIP_DEFLATED) as out:
    for n in z.namelist():
        out.writestr(n, z.read(n), compress_type=zipfile.ZIP_STORED if n == 'resources.arsc' else zipfile.ZIP_DEFLATED)
    out.write(dex / 'classes.dex', 'classes.dex')
run([bt / 'zipalign.exe', '-f', '4', stage / 'unsigned.apk', stage / 'aligned.apk'], 'align')
final = root / 'outputs/校园跑助手-v1.3.7.apk'
run([*jvm, '-cp', bt / 'lib/apksigner.jar', 'com.android.apksigner.ApkSignerTool', 'sign', '--key', sign_key, '--cert', sign_cert, '--v4-signing-enabled', 'false', '--out', final, stage / 'aligned.apk'], 'sign')
run([*jvm, '-cp', bt / 'lib/apksigner.jar', 'com.android.apksigner.ApkSignerTool', 'verify', final], 'verify')
print(final)

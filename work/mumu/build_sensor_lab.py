from pathlib import Path
import subprocess, zipfile, os, hashlib, json

root = Path(__file__).resolve().parents[2]
work = root / 'work'
stage = Path(__file__).parent / 'sensor-lab'
src = stage / 'src' / 'local' / 'xbud' / 'sensorlab'
src.mkdir(parents=True, exist_ok=True)
java = Path(r'C:\Users\clont\Documents\ChatGPT\PCL CE\verification\Isekai133\temurin11\jdk-11.0.33+10-jre\bin\java.exe')
sdk = Path(r'C:\Users\clont\Documents\ChatGPT\class OS\.android-sdk')
bt = sdk / 'build-tools' / '35.0.0'
android = sdk / 'platforms' / 'android-35' / 'android.jar'
env = os.environ.copy()
env['TEMP'] = env['TMP'] = str(root / 'temp')

# Use the recovered listener's method bodies without changing its detector.
# MAX_SQL_CACHE_SIZE was independently read from the original DEX: 250.
original = work / 'apk_static' / 'decompiled' / 'AccelerometerListener.java'
source = original.read_text(encoding='utf-8')
source = source.replace('package defpackage;', 'package local.xbud.sensorlab;')
source = source.replace('import net.sqlcipher.database.SQLiteDatabase;', '')
source = source.replace('SQLiteDatabase.MAX_SQL_CACHE_SIZE', '250L')
(src / 'AccelerometerListener.java').write_text(source, encoding='utf-8')
(src / 'BaseSensorListener.java').write_text('package local.xbud.sensorlab; public interface BaseSensorListener { boolean start(); void stop(); }', encoding='utf-8')
(src / 'OnStepListener.java').write_text('package local.xbud.sensorlab; public interface OnStepListener { void mo2992case(int n); void mo2993try(float v); }', encoding='utf-8')
(src / 'SensorLabActivity.java').write_text(r'''
package local.xbud.sensorlab;
import android.app.Activity;
import android.os.Bundle;
import android.hardware.*;
import android.widget.*;
import android.util.Log;
import java.util.Locale;

public class SensorLabActivity extends Activity implements SensorEventListener {
    SensorManager manager;
    AccelerometerListener detector;
    TextView readings;
    int samples, steps;
    float x,y,z,min=Float.MAX_VALUE,max;
    long lastPaint;
    boolean active;
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        manager=(SensorManager)getSystemService(SENSOR_SERVICE);
        LinearLayout body=new LinearLayout(this);
        body.setOrientation(LinearLayout.VERTICAL); body.setPadding(28,32,28,32);
        TextView title=new TextView(this); title.setText("MuMu 运动传感器测试"); title.setTextSize(24); body.addView(title);
        TextView info=new TextView(this); info.setText("独立本地测试，不连接校园跑业务。\n复用已恢复的小步点 2.6.8 加速度计步算法；不会将步数写入原应用。"); info.setTextSize(16); info.setPadding(0,24,0,24); body.addView(info);
        readings=new TextView(this); readings.setTextSize(19); body.addView(readings);
        Button reset=new Button(this); reset.setText("重置读数"); body.addView(reset);
        reset.setOnClickListener(new android.view.View.OnClickListener(){public void onClick(android.view.View v){ stop(); samples=steps=0; min=Float.MAX_VALUE;max=0;start();paint(); }});
        setContentView(body);
    }
    void start() {
        if(active)return; active=true;
        detector=new AccelerometerListener(this);
        detector.m7195try(new OnStepListener(){ public void mo2992case(int n){steps+=n;Log.i("XbudSensorLab","STEP total="+steps);paint();} public void mo2993try(float v){} });
        detector.start();
        Sensor accelerometer=manager.getDefaultSensor(Sensor.TYPE_ACCELEROMETER);
        if(accelerometer!=null)manager.registerListener(this,accelerometer,SensorManager.SENSOR_DELAY_GAME);
    }
    void stop(){if(detector!=null)detector.stop();manager.unregisterListener(this);active=false;}
    @Override protected void onResume(){super.onResume();start();paint();}
    @Override protected void onPause(){stop();super.onPause();}
    void paint(){if(readings==null)return;readings.setText(String.format(Locale.US,
        "加速度事件：%d\n原算法步数：%d\nX / Y / Z：%.3f / %.3f / %.3f\n幅值：%.3f m/s²\n幅值范围：%.3f ~ %.3f\n硬件计步器：%s\n单步检测器：%s\n状态：%s",
        samples,steps,x,y,z,(float)Math.sqrt(x*x+y*y+z*z),min==Float.MAX_VALUE?0:min,max,
        manager.getDefaultSensor(19)==null?"不支持":"支持",manager.getDefaultSensor(18)==null?"不支持":"支持",active?"检测中":"已停止"));}
    @Override public void onSensorChanged(SensorEvent event){
        x=event.values[0];y=event.values[1];z=event.values[2];samples++;
        float magnitude=(float)Math.sqrt(x*x+y*y+z*z);min=Math.min(min,magnitude);max=Math.max(max,magnitude);
        long now=android.os.SystemClock.elapsedRealtime();
        if(now-lastPaint>=100){lastPaint=now;Log.i("XbudSensorLab",String.format(Locale.US,"SAMPLE n=%d steps=%d x=%.4f y=%.4f z=%.4f magnitude=%.4f",samples,steps,x,y,z,magnitude));paint();}
    }
    @Override public void onAccuracyChanged(Sensor sensor,int accuracy){}
}
''', encoding='utf-8')
manifest = stage / 'AndroidManifest.xml'
manifest.write_text('''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="local.xbud.sensorlab" android:versionCode="1" android:versionName="1.0">
<uses-sdk android:minSdkVersion="26" android:targetSdkVersion="35"/>
<application android:label="MuMu传感器测试" android:allowBackup="false" android:theme="@android:style/Theme.Material.Light.NoActionBar">
<activity android:name="local.xbud.sensorlab.SensorLabActivity" android:exported="true" android:screenOrientation="portrait"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity>
</application></manifest>''', encoding='utf-8')

def run(args, label):
    p = subprocess.run([str(x) for x in args], capture_output=True, env=env)
    (stage/(label+'.log')).write_bytes(p.stdout+p.stderr)
    if p.returncode:
        raise RuntimeError(label+': '+(p.stdout+p.stderr).decode('utf-8','replace')[-3000:])
    print(label, 'OK', flush=True)

classes = stage / 'classes'; classes.mkdir(exist_ok=True)
dex = stage / 'dex'; dex.mkdir(exist_ok=True)
jvm = [java, '-Xmx256m', '-Djava.io.tmpdir='+str(root/'temp')]
run([*jvm,'-cp',work/'tools/ecj-3.26.0.jar','org.eclipse.jdt.internal.compiler.batch.Main','-source','1.8','-target','1.8','-encoding','UTF-8','-bootclasspath',android,'-d',classes,*src.glob('*.java')], 'compile')
run([*jvm,'-cp',bt/'lib/d8.jar','com.android.tools.r8.D8','--lib',android,'--min-api','26','--output',dex,*classes.rglob('*.class')], 'dex')
run([bt/'aapt2.exe','link','-o',stage/'base.apk','-I',android,'--manifest',manifest], 'manifest')
with zipfile.ZipFile(stage/'base.apk') as original_apk, zipfile.ZipFile(stage/'unsigned.apk','w',zipfile.ZIP_DEFLATED) as z:
    for n in original_apk.namelist():z.writestr(n,original_apk.read(n),compress_type=zipfile.ZIP_STORED if n=='resources.arsc' else zipfile.ZIP_DEFLATED)
    z.write(dex/'classes.dex','classes.dex')
run([bt/'zipalign.exe','-f','4',stage/'unsigned.apk',stage/'aligned.apk'], 'align')
final = root / 'outputs' / 'MuMu-传感器测试-v1.0.apk'
run([*jvm,'-cp',bt/'lib/apksigner.jar','com.android.apksigner.ApkSignerTool','sign','--key',work/'diagnostic/build/diagnostic.pk8','--cert',work/'diagnostic/build/diagnostic.der','--v4-signing-enabled','false','--out',final,stage/'aligned.apk'], 'sign')
run([*jvm,'-cp',bt/'lib/apksigner.jar','com.android.apksigner.ApkSignerTool','verify',final], 'verify')
(stage/'source-metadata.json').write_text(json.dumps({'source_listener_sha256':hashlib.sha256(original.read_bytes()).hexdigest(),'constant_from_original_dex':250,'apk_sha256':hashlib.sha256(final.read_bytes()).hexdigest(),'business_network_permissions':False},indent=2),encoding='utf-8')
print(final, final.stat().st_size)

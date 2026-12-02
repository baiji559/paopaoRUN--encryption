from pathlib import Path
import os,subprocess,zipfile
root=Path(__file__).resolve().parents[2];stage=Path(__file__).parent/'probe';src=stage/'src/local/xbud/mumuprobe';src.mkdir(parents=True,exist_ok=True)
java=Path(r'C:\Users\clont\Documents\ChatGPT\PCL CE\verification\Isekai133\temurin11\jdk-11.0.33+10-jre\bin/java.exe')
sdk=root/'toolchain/android-sdk';bt=sdk/'build-tools/36.0.0';android=sdk/'platforms/android-37/android.jar'
if not android.exists():android=Path(r'C:\Users\clont\Documents\ChatGPT\class OS\.android-sdk\platforms\android-35\android.jar')
(src/'Probe.java').write_text(r'''
package local.xbud.mumuprobe;
import android.app.*;import android.os.*;import java.lang.reflect.*;
public class Probe extends Instrumentation {
 public void onCreate(Bundle b){super.onCreate(b);start();}
 public void onStart(){Bundle b=new Bundle();StringBuilder s=new StringBuilder();s.append("uid=").append(android.os.Process.myUid()).append("\n");
 try{Class<?> c=Class.forName("com.mumu.nemuinit.NemuInitManager");s.append("CLASS_FOUND\n");for(Method m:c.getDeclaredMethods())s.append(m.toGenericString()).append("\n");
 s.append("READ_LOCATION=").append(c.getMethod("callHost",String.class,String.class,String.class).invoke(null,"nemu","getCurrentLocation",""));
 }catch(Throwable e){s.append(e.toString());if(e.getCause()!=null)s.append(" cause=").append(e.getCause());}
 b.putString("result",s.toString());finish(Activity.RESULT_OK,b);}
}
''',encoding='utf8')
manifest=stage/'AndroidManifest.xml';manifest.write_text('''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="local.xbud.mumuprobe" android:versionCode="1" android:versionName="1.0"><uses-sdk android:minSdkVersion="26" android:targetSdkVersion="35"/><application android:label="MuMu本地接口诊断" android:allowBackup="false"/><instrumentation android:name="local.xbud.mumuprobe.Probe" android:targetPackage="local.xbud.mumuprobe"/></manifest>''',encoding='utf8')
os.environ['TEMP']=os.environ['TMP']=str(root/'temp')
def run(args,name):
 p=subprocess.run([str(a) for a in args],capture_output=True);(stage/(name+'.log')).write_bytes(p.stdout+p.stderr)
 if p.returncode:raise RuntimeError(name+': '+(p.stdout+p.stderr).decode('utf8','replace')[-1500:])
classes=stage/'classes';classes.mkdir(exist_ok=True);dex=stage/'dex';dex.mkdir(exist_ok=True)
jvm=[java,'-Xmx256m','-Djava.io.tmpdir='+str(root/'temp')]
run([*jvm,'-cp',root/'work/tools/ecj-3.26.0.jar','org.eclipse.jdt.internal.compiler.batch.Main','-source','1.8','-target','1.8','-encoding','UTF-8','-bootclasspath',android,'-d',classes,*src.glob('*.java')],'compile')
run([*jvm,'-cp',bt/'lib/d8.jar','com.android.tools.r8.D8','--lib',android,'--min-api','26','--output',dex,*classes.rglob('*.class')],'dex')
run([bt/'aapt2.exe','link','-o',stage/'base.apk','-I',android,'--manifest',manifest],'manifest')
with zipfile.ZipFile(stage/'base.apk') as z,zipfile.ZipFile(stage/'unsigned.apk','w',zipfile.ZIP_DEFLATED) as out:
 for n in z.namelist():out.writestr(n,z.read(n),compress_type=zipfile.ZIP_STORED if n=='resources.arsc' else zipfile.ZIP_DEFLATED)
 out.write(dex/'classes.dex','classes.dex')
run([bt/'zipalign.exe','-f','4',stage/'unsigned.apk',stage/'aligned.apk'],'align')
final=stage/'MuMu接口诊断.apk'
run([*jvm,'-cp',bt/'lib/apksigner.jar','com.android.apksigner.ApkSignerTool','sign','--key',root/'work/diagnostic/build/diagnostic.pk8','--cert',root/'work/diagnostic/build/diagnostic.der','--v4-signing-enabled','false','--out',final,stage/'aligned.apk'],'sign')
print(final)

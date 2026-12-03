from pathlib import Path
import subprocess,zipfile,os

task=Path(__file__).resolve().parents[2];work=task/'work';stage=Path(__file__).parent/'ui-reader';src=stage/'src/local/xbud/uireader'
src.mkdir(parents=True,exist_ok=True)
java=Path(r'C:\Users\clont\Documents\ChatGPT\PCL CE\verification\Isekai133\temurin11\jdk-11.0.33+10-jre\bin\java.exe')
sdk=Path(r'C:\Users\clont\Documents\ChatGPT\class OS\.android-sdk');bt=sdk/'build-tools/35.0.0';android=sdk/'platforms/android-35/android.jar'
(src/'Reader.java').write_text(r'''
package local.xbud.uireader;
import android.app.*;
import android.os.*;
import android.view.accessibility.AccessibilityNodeInfo;
import android.accessibilityservice.AccessibilityServiceInfo;
import android.graphics.Rect;
import android.view.InputEvent;
import android.view.MotionEvent;
import org.json.*;
public class Reader extends Instrumentation {
 int seconds=1;String action="read";boolean full=false;
 @Override public void onCreate(Bundle args){super.onCreate(args);if(args!=null){action=args.getString("action","read");full=args.getString("full","false").equals("true");try{seconds=Math.max(1,Math.min(600,Integer.parseInt(args.getString("seconds","1"))));}catch(Exception ignored){}}start();}
 @Override public void onStart(){
  UiAutomation automation=getUiAutomation();
  if(action.equals("zoom-out")){zoomOut(automation);finish(Activity.RESULT_OK,new Bundle());return;}
  AccessibilityServiceInfo info=automation.getServiceInfo();info.flags|=AccessibilityServiceInfo.FLAG_REPORT_VIEW_IDS;info.notificationTimeout=0;info.packageNames=new String[]{"run.xbud.android"};automation.setServiceInfo(info);
  long end=SystemClock.elapsedRealtime()+seconds*1000L;
  try{do{JSONObject snapshot=new JSONObject();JSONArray nodes=new JSONArray();AccessibilityNodeInfo root=automation.getRootInActiveWindow();for(int retry=0;root==null&&retry<8;retry++){SystemClock.sleep(100);root=automation.getRootInActiveWindow();}snapshot.put("package",root==null?JSONObject.NULL:root.getPackageName());if(root!=null){visit(root,nodes,0);root.recycle();}snapshot.put("nodes",nodes);Bundle output=new Bundle();output.putString("snapshot",snapshot.toString());sendStatus(0,output);if(seconds<=1)break;SystemClock.sleep(700);}while(SystemClock.elapsedRealtime()<end);}
  catch(Exception e){Bundle output=new Bundle();output.putString("reader_error",e.toString());sendStatus(1,output);}
  finish(Activity.RESULT_OK,new Bundle());
 }
 void visit(AccessibilityNodeInfo n,JSONArray out,int depth)throws JSONException{
  if(depth>45||out.length()>500)return;String id=n.getViewIdResourceName();CharSequence text=n.getText();
  if(full&&n.isVisibleToUser()){Rect b=new Rect();n.getBoundsInScreen(b);JSONObject row=new JSONObject();row.put("id",id==null?"":id.substring(id.lastIndexOf('/')+1));row.put("text",text==null?(n.getContentDescription()==null?"":n.getContentDescription().toString()):text.toString());row.put("bounds",new JSONArray(new int[]{b.left,b.top,b.right,b.bottom}));row.put("clickable",n.isClickable());out.put(row);}
  if(id!=null&&id.startsWith("run.xbud.android:id/")&&text!=null){String shortId=id.substring(id.lastIndexOf('/')+1);boolean allowed=shortId.equals("tvDistance")||shortId.equals("tvTime")||shortId.equals("tvStep")||shortId.equals("tvSpeed")||shortId.equals("tvGPSState")||shortId.equals("tv_title")||shortId.equals("tv_msg")||(shortId.toLowerCase().contains("point")&&!shortId.equals("tvPoints"))||shortId.startsWith("btn");if(allowed){Rect b=new Rect();n.getBoundsInScreen(b);JSONObject row=new JSONObject();row.put("id",shortId);row.put("text",text.toString());row.put("bounds",new JSONArray(new int[]{b.left,b.top,b.right,b.bottom}));out.put(row);}}
  for(int i=0;i<n.getChildCount();i++){AccessibilityNodeInfo c=n.getChild(i);if(c!=null){visit(c,out,depth+1);c.recycle();}}
 }
 void zoomOut(UiAutomation a){
  AccessibilityNodeInfo root=a.getRootInActiveWindow();if(root==null)return;Rect bounds=new Rect();root.getBoundsInScreen(bounds);String pkg=String.valueOf(root.getPackageName());root.recycle();if(!pkg.equals("run.xbud.android"))return;
  float cx=bounds.width()*.5f,cy=bounds.height()*.43f;long down=SystemClock.uptimeMillis();
  MotionEvent.PointerProperties[] props=new MotionEvent.PointerProperties[2];MotionEvent.PointerCoords[] coords=new MotionEvent.PointerCoords[2];
  for(int i=0;i<2;i++){props[i]=new MotionEvent.PointerProperties();props[i].id=i;props[i].toolType=MotionEvent.TOOL_TYPE_FINGER;coords[i]=new MotionEvent.PointerCoords();coords[i].pressure=1;coords[i].size=1;coords[i].y=cy;coords[i].x=cx+(i==0?-1:1)*bounds.width()*.3f;}
  inject(a,down,MotionEvent.ACTION_DOWN,1,props,coords);inject(a,down,MotionEvent.ACTION_POINTER_DOWN|(1<<MotionEvent.ACTION_POINTER_INDEX_SHIFT),2,props,coords);
  for(int step=1;step<=18;step++){float r=bounds.width()*(.3f-.17f*step/18);coords[0].x=cx-r;coords[1].x=cx+r;inject(a,down,MotionEvent.ACTION_MOVE,2,props,coords);SystemClock.sleep(22);}
  inject(a,down,MotionEvent.ACTION_POINTER_UP|(1<<MotionEvent.ACTION_POINTER_INDEX_SHIFT),2,props,coords);inject(a,down,MotionEvent.ACTION_UP,1,props,coords);
 }
 void inject(UiAutomation a,long down,int action,int count,MotionEvent.PointerProperties[] p,MotionEvent.PointerCoords[] c){MotionEvent e=MotionEvent.obtain(down,SystemClock.uptimeMillis(),action,count,p,c,0,0,1,1,0,0,android.view.InputDevice.SOURCE_TOUCHSCREEN,0);a.injectInputEvent(e,true);e.recycle();}
}
''',encoding='utf8')
manifest=stage/'AndroidManifest.xml'
manifest.write_text('''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="local.xbud.uireader" android:versionCode="2" android:versionName="1.1"><uses-sdk android:minSdkVersion="26" android:targetSdkVersion="35"/><application android:label="本地运动读数" android:allowBackup="false"/><instrumentation android:name="local.xbud.uireader.Reader" android:targetPackage="local.xbud.uireader" android:functionalTest="true"/></manifest>''',encoding='utf8')
env=os.environ.copy();env['TEMP']=env['TMP']=str(task/'temp')
def run(args,label):
 p=subprocess.run([str(x) for x in args],capture_output=True,env=env);(stage/(label+'.log')).write_bytes(p.stdout+p.stderr)
 if p.returncode:raise RuntimeError(label+': '+(p.stdout+p.stderr).decode('utf8','replace')[-2200:])
 print(label,'OK',flush=True)
classes=stage/'classes';classes.mkdir(exist_ok=True);dex=stage/'dex';dex.mkdir(exist_ok=True);jvm=[java,'-Xmx256m','-Djava.io.tmpdir='+str(task/'temp')]
run([*jvm,'-cp',work/'tools/ecj-3.26.0.jar','org.eclipse.jdt.internal.compiler.batch.Main','-source','1.8','-target','1.8','-encoding','UTF-8','-bootclasspath',android,'-d',classes,*src.glob('*.java')],'compile')
run([*jvm,'-cp',bt/'lib/d8.jar','com.android.tools.r8.D8','--lib',android,'--min-api','26','--output',dex,*classes.rglob('*.class')],'dex')
run([bt/'aapt2.exe','link','-o',stage/'base.apk','-I',android,'--manifest',manifest],'manifest')
with zipfile.ZipFile(stage/'base.apk') as z,zipfile.ZipFile(stage/'unsigned.apk','w',zipfile.ZIP_DEFLATED) as target:
 for n in z.namelist():target.writestr(n,z.read(n),compress_type=zipfile.ZIP_STORED if n=='resources.arsc' else zipfile.ZIP_DEFLATED)
 target.write(dex/'classes.dex','classes.dex')
run([bt/'zipalign.exe','-f','4',stage/'unsigned.apk',stage/'aligned.apk'],'align')
final=task/'outputs/MuMu-本地运动读数-v1.1.apk'
run([*jvm,'-cp',bt/'lib/apksigner.jar','com.android.apksigner.ApkSignerTool','sign','--key',work/'diagnostic/build/diagnostic.pk8','--cert',work/'diagnostic/build/diagnostic.der','--v4-signing-enabled','false','--out',final,stage/'aligned.apk'],'sign')
run([*jvm,'-cp',bt/'lib/apksigner.jar','com.android.apksigner.ApkSignerTool','verify',final],'verify')
print(final)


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

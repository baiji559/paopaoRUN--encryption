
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

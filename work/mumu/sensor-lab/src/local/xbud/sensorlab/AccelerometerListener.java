package local.xbud.sensorlab;

import android.content.Context;
import android.hardware.Sensor;
import android.hardware.SensorEvent;
import android.hardware.SensorEventListener;
import android.hardware.SensorManager;


/* compiled from: AccelerometerListener.java */
/* renamed from: v0, reason: use source file name */
/* loaded from: C:\Users\clont\Documents\Codex\2026-11-26\new-chat-2\work\apk_static\restored_6.dex */
public class AccelerometerListener implements BaseSensorListener, SensorEventListener {

    /* renamed from: class, reason: not valid java name */
    private SensorManager f7893class;

    /* renamed from: const, reason: not valid java name */
    private OnStepListener f7894const;

    /* renamed from: if, reason: not valid java name */
    private Context f7897if;

    /* renamed from: final, reason: not valid java name */
    private float[] f7896final = new float[3];

    /* renamed from: super, reason: not valid java name */
    private final int f7903super = 4;

    /* renamed from: throw, reason: not valid java name */
    private float[] f7905throw = new float[4];

    /* renamed from: while, reason: not valid java name */
    private int f7907while = 0;

    /* renamed from: import, reason: not valid java name */
    private boolean f7898import = false;

    /* renamed from: native, reason: not valid java name */
    private int f7899native = 0;

    /* renamed from: public, reason: not valid java name */
    private int f7900public = 0;

    /* renamed from: return, reason: not valid java name */
    private float f7901return = 0.0f;

    /* renamed from: static, reason: not valid java name */
    private float f7902static = 0.0f;

    /* renamed from: switch, reason: not valid java name */
    private long f7904switch = 0;

    /* renamed from: throws, reason: not valid java name */
    private float f7906throws = 0.0f;

    /* renamed from: default, reason: not valid java name */
    private float f7895default = 2.0f;

    public AccelerometerListener(Context context) {
        this.f7897if = context;
    }

    /* renamed from: do, reason: not valid java name */
    private float m7191do(float[] fArr, int i) {
        float f = 0.0f;
        for (int i2 = 0; i2 < i; i2++) {
            f += fArr[i2];
        }
        float f2 = f / 4.0f;
        if (f2 >= 8.0f) {
            return 4.3f;
        }
        if (f2 >= 7.0f && f2 < 8.0f) {
            return 3.3f;
        }
        if (f2 < 4.0f || f2 >= 7.0f) {
            return (f2 < 3.0f || f2 >= 4.0f) ? 1.3f : 2.0f;
        }
        return 2.3f;
    }

    /* renamed from: for, reason: not valid java name */
    private boolean m7192for(float f, float f2) {
        boolean z = this.f7898import;
        if (f >= f2) {
            this.f7898import = true;
            this.f7899native++;
        } else {
            this.f7900public = this.f7899native;
            this.f7899native = 0;
            this.f7898import = false;
        }
        boolean z2 = this.f7898import;
        if (!z2 && z && (this.f7900public >= 2 || f2 >= 20.0f)) {
            this.f7901return = f2;
            return true;
        }
        if (!z && z2) {
            this.f7902static = f2;
        }
        return false;
    }

    /* renamed from: if, reason: not valid java name */
    private void m7193if(float f) {
        float f2 = this.f7906throws;
        if (f2 == 0.0f) {
            this.f7906throws = f;
        } else if (m7192for(f, f2)) {
            long j = this.f7904switch;
            long currentTimeMillis = System.currentTimeMillis();
            long j2 = currentTimeMillis - j;
            long j3 = 250L;
            if (j2 >= j3 && this.f7901return - this.f7902static >= this.f7895default) {
                this.f7904switch = currentTimeMillis;
                this.f7894const.mo2992case(1);
            }
            if (j2 >= j3) {
                float f3 = this.f7901return;
                float f4 = this.f7902static;
                if (f3 - f4 >= 1.3f) {
                    this.f7904switch = currentTimeMillis;
                    this.f7895default = m7194new(f3 - f4);
                }
            }
        }
        this.f7906throws = f;
    }

    /* renamed from: new, reason: not valid java name */
    private float m7194new(float f) {
        float f2 = this.f7895default;
        int i = this.f7907while;
        if (i < 4) {
            this.f7905throw[i] = f;
            this.f7907while = i + 1;
            return f2;
        }
        float m7191do = m7191do(this.f7905throw, 4);
        float[] fArr = this.f7905throw;
        System.arraycopy(fArr, 1, fArr, 0, 3);
        this.f7905throw[3] = f;
        return m7191do;
    }

    @Override // android.hardware.SensorEventListener
    public void onAccuracyChanged(Sensor sensor, int i) {
    }

    @Override // android.hardware.SensorEventListener
    public void onSensorChanged(SensorEvent sensorEvent) {
        System.arraycopy(sensorEvent.values, 0, this.f7896final, 0, 3);
        float[] fArr = this.f7896final;
        m7193if((float) Math.sqrt((fArr[0] * fArr[0]) + (fArr[1] * fArr[1]) + (fArr[2] * fArr[2])));
    }

    @Override // defpackage.BaseSensorListener
    public boolean start() {
        Sensor defaultSensor;
        SensorManager sensorManager = (SensorManager) this.f7897if.getApplicationContext().getSystemService("sensor");
        this.f7893class = sensorManager;
        if (sensorManager == null || (defaultSensor = sensorManager.getDefaultSensor(1)) == null) {
            return false;
        }
        this.f7893class.registerListener(this, defaultSensor, 2);
        return true;
    }

    @Override // defpackage.BaseSensorListener
    public void stop() {
        try {
            SensorManager sensorManager = this.f7893class;
            if (sensorManager != null) {
                sensorManager.unregisterListener(this);
            }
        } catch (Exception e) {
            e.printStackTrace();
        }
    }

    /* renamed from: try, reason: not valid java name */
    public void m7195try(OnStepListener onStepListener) {
        this.f7894const = onStepListener;
    }
}

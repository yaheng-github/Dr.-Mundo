package com.langqi.fakegps;

import android.Manifest;
import android.app.AppOpsManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.location.Criteria;
import android.location.Location;
import android.location.LocationManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Process;
import android.os.SystemClock;
import android.util.Log;

import java.util.LinkedHashSet;
import java.util.Set;

/** All state transitions run on the main looper. Only the owning desktop can send points. */
public class LocationMockService extends Service {
    private static final String TAG = "langqi_log";
    private static final String ACTION = "com.langqi.fakegps.PC_COMMAND";
    private static final String GPS = LocationManager.GPS_PROVIDER;
    private static final String NETWORK = LocationManager.NETWORK_PROVIDER;
    private final Set<String> providers = new LinkedHashSet<>();
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable timeout = () -> finishSession("电脑连接超时，已停止");
    private LocationManager locations;
    private Location previous;
    private FusionMonitor fusion;
    private String session;
    private boolean registered;
    private long timeoutMs = 12000;
    static String status = "等待电脑连接";
    static String comparison = "";
    static int points;
    static boolean gpsOnly;
    static boolean active;

    @Override public void onCreate() {
        super.onCreate();
        locations = getSystemService(LocationManager.class);
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel("pc_location",
                "电脑连接状态", NotificationManager.IMPORTANCE_LOW));
        PendingIntent open = PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class),
                PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        startForeground(1, new Notification.Builder(this, "pc_location")
                .setSmallIcon(R.drawable.ic_launcher_foreground)
                .setContentTitle("FakeGPS · 电脑控制中")
                .setContentText("点击查看连接状态或停止模拟定位")
                .setContentIntent(open).setOngoing(true).build());
        IntentFilter filter = new IntentFilter(ACTION);
        // The adb shell holds DUMP. Ordinary apps must not be able to issue commands.
        if (Build.VERSION.SDK_INT >= 33) {
            registerReceiver(receiver, filter, Manifest.permission.DUMP, null, Context.RECEIVER_EXPORTED);
        } else {
            registerReceiver(receiver, filter, Manifest.permission.DUMP, null);
        }
        registered = true;
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        String requested = intent == null ? null : intent.getStringExtra("session");
        if (session == null) {
            if (requested == null || !requested.matches("[a-f0-9]{32}")) {
                stopSelf();
                return START_NOT_STICKY;
            }
            session = requested;
            active = true;
            points = 0;
            gpsOnly = false;
            comparison = "";
            status = "正在连接电脑";
            renew();
        }
        return START_NOT_STICKY;
    }

    private void renew() {
        handler.removeCallbacks(timeout);
        handler.postDelayed(timeout, timeoutMs);
    }

    @SuppressWarnings("deprecation")
    private void checkAccess() {
        // Some Android versions silently ignore writes after the mock app changes.
        AppOpsManager ops = getSystemService(AppOpsManager.class);
        if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED ||
                ops.checkOpNoThrow("android:mock_location", Process.myUid(), getPackageName())
                        != AppOpsManager.MODE_ALLOWED) {
            throw new SecurityException();
        }
        if (Build.VERSION.SDK_INT >= 28 && !locations.isLocationEnabled()) {
            throw new IllegalStateException();
        }
    }

    @SuppressWarnings("deprecation")
    private void addProvider(String name) {
        boolean gps = GPS.equals(name);
        locations.addTestProvider(name, !gps, gps, false, false, true, true, true,
                gps ? Criteria.POWER_HIGH : Criteria.POWER_LOW,
                gps ? Criteria.ACCURACY_FINE : Criteria.ACCURACY_COARSE);
        providers.add(name);
        locations.setTestProviderEnabled(name, true);
    }

    private static double number(Intent intent, String key) {
        String text = intent.getStringExtra(key);
        if (text == null) throw new IllegalArgumentException(key);
        double value = Double.parseDouble(text);
        if (!Double.isFinite(value)) throw new IllegalArgumentException(key);
        return value;
    }

    private static Location parsePoint(Intent intent) {
        Location point = new Location(GPS);
        point.setLatitude(number(intent, "lat"));
        point.setLongitude(number(intent, "lng"));
        point.setAltitude(number(intent, "alt"));
        point.setBearing((float) number(intent, "bea"));
        point.setSpeed((float) number(intent, "speed"));
        point.setAccuracy((float) number(intent, "acc"));
        if (Math.abs(point.getLatitude()) > 90 || Math.abs(point.getLongitude()) > 180 ||
                !Float.isFinite(point.getSpeed()) || point.getSpeed() < 0 ||
                !Float.isFinite(point.getAccuracy()) || point.getAccuracy() <= 0 ||
                !Float.isFinite(point.getBearing())) throw new IllegalArgumentException();
        point.setTime(System.currentTimeMillis());
        point.setElapsedRealtimeNanos(SystemClock.elapsedRealtimeNanos());
        return point;
    }

    @SuppressWarnings("deprecation")
    private void verify(String provider, Location expected) {
        Location actual = locations.getLastKnownLocation(provider);
        // Compare the monotonic timestamp too: a stale point may have the same coordinates.
        if (actual == null || !actual.isFromMockProvider() ||
                actual.getElapsedRealtimeNanos() != expected.getElapsedRealtimeNanos() ||
                Math.abs(actual.getLatitude() - expected.getLatitude()) > 0.000001 ||
                Math.abs(actual.getLongitude() - expected.getLongitude()) > 0.000001) {
            throw new IllegalStateException();
        }
    }

    private void closeFusion() {
        if (fusion != null) {
            comparison = "上次采样 · " + fusion.summary();
            fusion.close();
            fusion = null;
        }
    }

    private final BroadcastReceiver receiver = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (!isOrderedBroadcast() || !ACTION.equals(intent.getAction())) return;
            if (session == null || !session.equals(intent.getStringExtra("session"))) {
                setResultCode(409);
                return;
            }
            String op = intent.getStringExtra("op");
            if ("stop".equals(op)) {
                setResultCode(finishSession("已停止") ? 204 : 503);
                return;
            }
            int error = 500;
            try {
                checkAccess();
                if ("hello".equals(op)) {
                    if (providers.isEmpty()) {
                        // Never create an extra network provider on GPS-only devices.
                        // Removing a synthetic provider can race the system fused listener.
                        java.util.List<String> available = locations.getAllProviders();
                        gpsOnly = !available.contains(NETWORK);
                        if (!available.contains(GPS)) {
                            setResultCode(finishSession("设备缺少 GPS 定位服务") ? 508 : 503);
                            return;
                        }
                        if (gpsOnly && !intent.getBooleanExtra("extended_stats", false)) {
                            setResultCode(finishSession("仅 GPS 设备请更新电脑端") ? 509 : 503);
                            return;
                        }
                        addProvider(GPS);
                        if (!gpsOnly) addProvider(NETWORK);
                        fusion = new FusionMonitor(locations, intent.getBooleanExtra("observe_fused", true),
                                intent.getBooleanExtra("extended_stats", false));
                    }
                    timeoutMs = Math.min(150000, Math.max(12000, intent.getIntExtra("timeout", 12000)));
                    status = "电脑已连接";
                    renew();
                    setResultCode(201);
                    return;
                }
                if (!"point".equals(op) || fusion == null || providers.size() != (gpsOnly ? 1 : 2)) {
                    setResultCode(400);
                    return;
                }
                error = 400;
                Location point = parsePoint(intent);
                if (previous != null) {
                    error = 506;
                    verify(GPS, previous);
                    error = 507;
                    if (!gpsOnly) verify(NETWORK, previous);
                }
                error = 501;
                locations.setTestProviderLocation(GPS, point);
                if (!gpsOnly) {
                    error = 502;
                    Location network = new Location(point);
                    network.setProvider(NETWORK);
                    locations.setTestProviderLocation(NETWORK, network);
                }
                error = 504;
                verify(GPS, point);
                error = 505;
                if (!gpsOnly) verify(NETWORK, point);
                previous = point;
                fusion.record(point);
                comparison = fusion.summary();
                setResultData(fusion.data(gpsOnly));
                points++;
                renew();
                // A successful write call alone does not confirm the cached location.
                setResultCode(200);
            } catch (RuntimeException e) {
                if (e instanceof SecurityException) error = 403;
                Log.e(TAG, "PC command failed " + error + " " + e.getClass().getSimpleName());
                setResultCode(finishSession("定位失败，错误码 " + error) ? error : 503);
            }
        }
    };

    private boolean removeProviders() {
        for (String name : new LinkedHashSet<>(providers)) {
            try {
                locations.removeTestProvider(name);
                providers.remove(name);
                Log.i(TAG, "Removed test provider " + name);
            } catch (RuntimeException e) {
                Log.e(TAG, "Cleanup failed " + name + " " + e.getClass().getSimpleName());
            }
        }
        if (!providers.isEmpty()) status = "清理失败，请检查系统定位";
        return providers.isEmpty();
    }

    private boolean finishSession(String message) {
        status = message;
        session = null;
        previous = null;
        handler.removeCallbacks(timeout);
        closeFusion();
        boolean ok = removeProviders();
        stopSelf();
        return ok;
    }

    @Override public void onDestroy() {
        active = false;
        closeFusion();
        handler.removeCallbacks(timeout);
        if (registered) unregisterReceiver(receiver);
        if (session != null) status = "已停止";
        removeProviders();
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent intent) { return null; }
}

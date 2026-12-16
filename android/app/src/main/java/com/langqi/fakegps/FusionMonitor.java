package com.langqi.fakegps;

import android.location.Location;
import android.location.LocationListener;
import android.location.LocationManager;
import android.os.Build;
import android.os.Looper;
import android.os.SystemClock;
import android.util.Log;

import java.util.ArrayDeque;
import java.util.Locale;

/** Session-scoped reader. No test provider is registered for fused locations. */
final class FusionMonitor {
    private final LocationManager manager;
    private final ArrayDeque<Location> submitted = new ArrayDeque<>();
    private LocationListener listener;
    private String state = "unsupported";
    private long startedNs;
    private long lastFixNs;
    private long cacheMs = -1;
    private int fixes;
    private int matches;

    FusionMonitor(LocationManager manager, boolean observe) {
        this.manager = manager;
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S) return;
        try {
            if (!manager.hasProvider(LocationManager.FUSED_PROVIDER)) return;
            if (!observe) {
                state = "passive";
                return;
            }
            startedNs = SystemClock.elapsedRealtimeNanos();
            listener = this::onLocation;
            manager.requestLocationUpdates(LocationManager.FUSED_PROVIDER, 500L, 0f,
                    listener, Looper.getMainLooper());
            state = "listening";
        } catch (RuntimeException e) {
            state = e instanceof SecurityException ? "denied" : "unavailable";
            close();
        }
    }

    void record(Location point) {
        if (listener != null) {
            // Keep only a bounded window of test points, never the user's observed coordinates.
            if (submitted.size() == 32) submitted.removeFirst();
            submitted.addLast(point);
        }
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S || "unsupported".equals(state)) return;
        try {
            Location cached = manager.getLastKnownLocation(LocationManager.FUSED_PROVIDER);
            cacheMs = cached == null ? -1 : age(cached.getElapsedRealtimeNanos());
        } catch (RuntimeException e) {
            cacheMs = -2;
        }
    }

    private static long age(long nanos) {
        return Math.max(0L, (SystemClock.elapsedRealtimeNanos() - nanos) / 1_000_000L);
    }

    private void onLocation(Location fix) {
        long ns = fix.getElapsedRealtimeNanos();
        if (listener == null || ns < startedNs || ns <= lastFixNs) return;
        lastFixNs = ns;
        fixes++;
        for (Location sent : submitted) {
            if (sent.getElapsedRealtimeNanos() == ns &&
                    Math.abs(sent.getLatitude() - fix.getLatitude()) <= 0.000001 &&
                    Math.abs(sent.getLongitude() - fix.getLongitude()) <= 0.000001) {
                matches++;
                break;
            }
        }
    }

    // Only statistics travel over adb. The desktop can still read the legacy numeric result.
    String data() {
        return "fr1:" + state + ":" + fixes + ":" + matches + ":" + cacheMs +
                ":" + (lastFixNs == 0 ? -1 : age(lastFixNs));
    }

    String summary() {
        String text;
        switch (state) {
            case "unsupported": return "当前系统不支持融合定位核验";
            case "denied": text = "系统未允许读取融合定位"; break;
            case "unavailable": text = "融合定位监听暂不可用"; break;
            case "passive": text = "只查看缓存，未监听融合定位"; break;
            default:
                text = fixes == 0 ? "正在等待系统融合定位回调" :
                        "融合定位收到 " + fixes + " 个新点，其中 " + matches + " 个与发送点一致";
        }
        String cache = cacheMs == -2 ? "缓存不可读" : cacheMs < 0 ? "暂无缓存" :
                String.format(Locale.ROOT, "缓存距采样时刻 %.1f 秒", cacheMs / 1000.0);
        return text + "\n" + cache;
    }

    void close() {
        LocationListener current = listener;
        listener = null;
        submitted.clear();
        if (current != null) {
            try {
                manager.removeUpdates(current);
            } catch (RuntimeException e) {
                Log.w("langqi_log", "Cannot unregister fused listener: " + e.getClass().getSimpleName());
            }
        }
    }
}

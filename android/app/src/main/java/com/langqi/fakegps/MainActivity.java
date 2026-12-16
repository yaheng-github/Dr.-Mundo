package com.langqi.fakegps;

import android.Manifest;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.widget.Button;
import android.widget.TextView;

import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;

/** The phone displays receiver state. Only the PC can start a route. */
public class MainActivity extends AppCompatActivity {
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable refresh = new Runnable() {
        @Override public void run() {
            TextView state = findViewById(R.id.status);
            state.setText(LocationMockService.status);
            TextView count = findViewById(R.id.count);
            count.setText(getString(LocationMockService.gpsOnly ? R.string.confirmed_gps : R.string.confirmed,
                    LocationMockService.points));
            TextView comparison = findViewById(R.id.comparison);
            comparison.setText(LocationMockService.comparison);
            comparison.setVisibility(LocationMockService.comparison.isEmpty() ? TextView.GONE : TextView.VISIBLE);
            Button permission = findViewById(R.id.permission);
            boolean granted = checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)
                    == PackageManager.PERMISSION_GRANTED;
            permission.setEnabled(!granted);
            permission.setText(granted ? R.string.granted : R.string.grant);
            findViewById(R.id.stop).setEnabled(LocationMockService.active);
            handler.postDelayed(this, 500);
        }
    };

    @Override protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        findViewById(R.id.permission).setOnClickListener(v -> requestLocation());
        findViewById(R.id.options).setOnClickListener(v -> {
            Intent options = new Intent(Settings.ACTION_APPLICATION_DEVELOPMENT_SETTINGS);
            if (options.resolveActivity(getPackageManager()) == null) options = new Intent(Settings.ACTION_SETTINGS);
            startActivity(options);
        });
        findViewById(R.id.stop).setOnClickListener(v ->
                new AlertDialog.Builder(this).setMessage("要结束当前电脑发起的模拟定位吗？")
                        .setNegativeButton("取消", null)
                        .setPositiveButton("停止", (dialog, which) ->
                                stopService(new Intent(this, LocationMockService.class))).show());
        if (savedInstanceState == null && checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION)
                != PackageManager.PERMISSION_GRANTED) requestLocation();
    }

    private void requestLocation() {
        requestPermissions(new String[]{Manifest.permission.ACCESS_COARSE_LOCATION,
                Manifest.permission.ACCESS_FINE_LOCATION}, 1);
    }

    @Override protected void onResume() {
        super.onResume();
        refresh.run();
    }

    @Override protected void onPause() {
        handler.removeCallbacks(refresh);
        super.onPause();
    }
}

package com.yunobase.tankei.controlled;

import android.app.Activity;
import android.content.pm.PackageManager;
import android.graphics.Insets;
import android.os.Bundle;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.TextView;

public final class LocalStopActivity extends Activity {
    interface Panel {
        void resume();
        void pause();
        void stopped();
        void permission(int request, boolean granted);
    }

    private final LocalStop stop = ControlledApplication.localStop();
    private Button action;
    private Panel panel;

    @Override protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setDecorFitsSystemWindows(false);
        setContentView(R.layout.local_stop);
        View root = findViewById(R.id.node_root);
        int margin = getResources().getDimensionPixelSize(R.dimen.tk_space_xl);
        int maxWidth = Math.round(getResources().getDisplayMetrics().density * 560);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            Insets bars = insets.getInsets(WindowInsets.Type.systemBars()
                    | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            int width = getWindowManager().getCurrentWindowMetrics().getBounds().width();
            int side = Math.max(margin, (width - bars.left - bars.right - maxWidth) / 2);
            view.setPadding(bars.left + side, bars.top, bars.right + side, bars.bottom);
            return insets;
        });
        action = findViewById(R.id.stop_action);
        panel = ((ControlledApplication) getApplication()).pairing(this);
        action.setFilterTouchesWhenObscured(true);
        action.setOnClickListener(view -> {
            render(stop.stop());
            if (panel != null) panel.stopped();
        });
    }

    @Override protected void onResume() {
        super.onResume();
        render(stop.state());
        if (panel != null) panel.resume();
    }

    @Override protected void onPause() {
        if (panel != null) panel.pause();
        super.onPause();
    }

    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request, permissions, results);
        if (panel != null) panel.permission(request,
                results.length == 1 && results[0] == PackageManager.PERMISSION_GRANTED);
    }

    void refreshStop() {
        render(stop.state());
    }

    private void render(LocalStop.State state) {
        TextView status = findViewById(R.id.stop_status);
        TextView detail = findViewById(R.id.stop_detail);
        TextView receipt = findViewById(R.id.stop_receipt);
        boolean paused = state == LocalStop.State.STOPPED;
        boolean unverified = state == LocalStop.State.UNVERIFIED;
        status.setText(paused ? R.string.paused : unverified ? R.string.unverified : R.string.offline);
        detail.setText(paused ? R.string.paused_detail
                : unverified ? R.string.unverified_detail : R.string.offline_detail);
        receipt.setText(paused || unverified ? R.string.receipt_unconfirmed : R.string.receipt_none);
        action.setText(paused ? R.string.stopped : unverified ? R.string.retry : R.string.stop);
        action.setEnabled(!paused);
    }
}

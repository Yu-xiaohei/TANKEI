package com.yunobase.tankei.controlled;

import android.app.Activity;
import android.graphics.Insets;
import android.os.Bundle;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.TextView;

public final class LocalStopActivity extends Activity {
    private final LocalStop stop = ControlledApplication.localStop();
    private Button action;

    @Override protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setDecorFitsSystemWindows(false);
        setContentView(R.layout.local_stop);
        View root = findViewById(R.id.node_root);
        int margin = getResources().getDimensionPixelSize(R.dimen.tk_space_xl);
        int maxWidth = Math.round(getResources().getDisplayMetrics().density * 560);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            Insets bars = insets.getInsets(WindowInsets.Type.systemBars()
                    | WindowInsets.Type.displayCutout());
            int width = getWindowManager().getCurrentWindowMetrics().getBounds().width();
            int side = Math.max(margin, (width - bars.left - bars.right - maxWidth) / 2);
            view.setPadding(bars.left + side, bars.top, bars.right + side, bars.bottom);
            return insets;
        });
        action = findViewById(R.id.stop_action);
        action.setOnClickListener(view -> render(stop.stop()));
    }

    @Override protected void onResume() {
        super.onResume();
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

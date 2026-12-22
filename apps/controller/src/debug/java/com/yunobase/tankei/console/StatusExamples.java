package com.yunobase.tankei.console;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.view.Gravity;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

final class StatusExamples {
    private final JSONArray samples;
    private final DeviceSummaryView summary;
    private final Button chooser;
    private int selected;

    static JSONObject read(Context context) {
        try (InputStream input = context.getAssets().open("packages/design/status.json")) {
            return new JSONObject(new String(input.readAllBytes(), StandardCharsets.UTF_8));
        } catch (IOException | JSONException error) {
            throw new IllegalStateException("Invalid debug status examples", error);
        }
    }

    StatusExamples(Activity activity, LinearLayout parent, int index) {
        JSONObject data = read(activity);
        samples = data.optJSONArray("samples");
        summary = new DeviceSummaryView(activity, data.optJSONObject("messages"));
        summary.setId(R.id.device_summary);
        summary.setBackgroundColor(activity.getColor(R.color.status_surface));
        int inset = activity.getResources().getDimensionPixelSize(R.dimen.tk_space_lg);
        Configuration config = activity.getResources().getConfiguration();
        boolean stacked = config.screenWidthDp < 270 * config.fontScale;
        LinearLayout toolbar = new LinearLayout(activity);
        toolbar.setPadding(inset, 0, inset, 0);
        toolbar.setGravity(Gravity.CENTER_VERTICAL);
        toolbar.setOrientation(stacked ? LinearLayout.VERTICAL : LinearLayout.HORIZONTAL);
        toolbar.setBackgroundResource(R.drawable.status_mist);
        TextView label = new TextView(activity);
        Typography.LABEL.applyTo(label);
        label.setText(R.string.simulation);
        label.setTextColor(activity.getColor(R.color.tk_muted));
        toolbar.addView(label);
        chooser = new Button(activity, null, android.R.attr.borderlessButtonStyle);
        chooser.setId(R.id.status_sample);
        label.setLabelFor(R.id.status_sample);
        Typography.BODY.applyTo(chooser);
        chooser.setTextColor(activity.getColor(R.color.tk_action_text));
        chooser.setMinHeight(activity.getResources().getDimensionPixelSize(R.dimen.tk_touch));
        chooser.setGravity((stacked ? Gravity.START : Gravity.END) | Gravity.CENTER_VERTICAL);
        chooser.setPadding(stacked ? 0 : inset, 0, 0, 0);
        chooser.setCompoundDrawablesRelativeWithIntrinsicBounds(0, 0, android.R.drawable.arrow_down_float, 0);
        chooser.setCompoundDrawableTintList(ColorStateList.valueOf(activity.getColor(R.color.tk_action_text)));
        chooser.setCompoundDrawablePadding(inset / 2);
        if (stacked) toolbar.addView(chooser, LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        else toolbar.addView(chooser, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1));
        parent.addView(toolbar);
        parent.addView(summary);

        String[] labels = new String[samples.length()];
        for (int i = 0; i < labels.length; i++) labels[i] = samples.optJSONObject(i).optString("label");
        chooser.setOnClickListener(v -> new AlertDialog.Builder(activity)
                .setTitle(R.string.simulation)
                .setSingleChoiceItems(labels, selected, (dialog, which) -> {
                    show(which);
                    dialog.dismiss();
                })
                .setNegativeButton(android.R.string.cancel, null).show());
        show(index >= 0 && index < samples.length() ? index : 0);
    }

    int current() { return selected; }

    private void show(int index) {
        selected = index;
        JSONObject sample = samples.optJSONObject(index);
        chooser.setText(sample.optString("label"));
        long request = summary.select(sample);
        JSONObject device = sample.optJSONObject("device");
        if (device != null) summary.accept(request, device);
    }
}

package com.yunobase.tankei.console;

import static android.view.ViewGroup.LayoutParams.MATCH_PARENT;
import static android.view.ViewGroup.LayoutParams.WRAP_CONTENT;

import android.content.Context;
import android.content.res.Configuration;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

/** Read-only projection of a single selection. No timers or inferred connection or execution state. */
public final class DeviceSummaryView extends LinearLayout {
    private final JSONObject messages;
    private final int gap, inset;
    private final boolean stacked;
    private long generation;
    private String expectedKey;

    public DeviceSummaryView(Context context, JSONObject messages) {
        super(context);
        this.messages = messages;
        gap = getResources().getDimensionPixelSize(R.dimen.tk_space_xs);
        inset = getResources().getDimensionPixelSize(R.dimen.tk_space_lg);
        Configuration config = getResources().getConfiguration();
        stacked = config.screenWidthDp < 360 * config.fontScale;
        setOrientation(VERTICAL);
        setBackgroundColor(context.getColor(R.color.tk_paper));
        setPadding(inset, 0, inset, 0);
    }

    public long select(JSONObject selection) {
        generation++;
        expectedKey = null;
        int previousHeight = getHeight();
        removeAllViews();
        String access = field(selection, "access", "");
        String phase = field(selection, "phase", "");
        String state;
        if (!access.equals("granted")) {
            state = access.equals("signedOut") ? "signedOut" : "revoked";
        } else if (phase.equals("empty")) {
            state = "empty";
        } else {
            state = "loading";
            if (phase.equals("ready")) expectedKey = field(selection, "key", null);
        }
        setMinimumHeight(Math.max(inset * 20, state.equals("loading") ? previousHeight : 0));
        TextView placeholder = line(this, messages.optString(state), Typography.BODY, R.color.tk_muted);
        placeholder.setGravity(Gravity.CENTER);
        placeholder.setPadding(0, inset * 5, 0, inset);
        return generation;
    }

    public void accept(long request, JSONObject device) {
        if (request != generation || expectedKey == null || device == null
                || !expectedKey.equals(device.opt("key"))) return;
        expectedKey = null;
        removeAllViews();
        setMinimumHeight(0);

        LinearLayout identity = section();
        LinearLayout top = group(identity, stacked);
        TextView name = line(top, field(device, "alias"), Typography.TITLE, R.color.tk_ink);
        name.setAccessibilityHeading(true);
        if (!stacked) name.setLayoutParams(new LayoutParams(0, WRAP_CONTENT, 1));
        TextView link = line(top, field(device, "link"), Typography.SUBHEAD, R.color.tk_ink);
        if (!stacked) link.setLayoutParams(new LayoutParams(WRAP_CONTENT, WRAP_CONTENT));
        line(identity, field(device, "model"), Typography.LABEL, R.color.tk_muted);
        line(identity, messages.optString("reported") + "  " + field(device, "reported"),
                Typography.LABEL, R.color.tk_muted).setPadding(0, gap * 2, 0, 0);

        detail("permit", field(device, "reason"),
                field(device, "permit", messages.optString("unknownPermit")));
        JSONObject task = device.optJSONObject("task");
        if (task != null && Boolean.TRUE.equals(task.opt("visible"))) {
            detail("task", field(task, "title") + " · " + field(task, "stage"),
                    field(task, "outcome", messages.optString("unknownOutcome")));
        } else if (device.has("task") && device.isNull("task")) {
            detail("task", "", messages.optString("idle"));
        }

        JSONArray metrics = device.optJSONArray("metrics");
        if (metrics == null || metrics.length() == 0) return;
        LinearLayout readings = section();
        readings.setScreenReaderFocusable(false);
        line(readings, messages.optString("metrics"), Typography.LABEL, R.color.tk_muted)
                .setAccessibilityHeading(true);
        boolean vertical = stacked || metrics.length() > 3;
        LinearLayout grid = group(readings, vertical);
        for (int i = 0; i < metrics.length(); i++) {
            JSONObject metric = metrics.optJSONObject(i);
            if (metric == null) continue;
            LinearLayout cell = group(grid, true);
            cell.setScreenReaderFocusable(true);
            cell.setPadding(0, gap * 2, gap, 0);
            if (!vertical) cell.setLayoutParams(new LayoutParams(0, WRAP_CONTENT, 1));
            line(cell, field(metric, "label"), Typography.LABEL, R.color.tk_muted);
            String sampled = field(metric, "sampled", "");
            String value = field(metric, "value", "");
            boolean missing = sampled.isEmpty() || value.isEmpty();
            line(cell, missing ? messages.optString("missing") : value, Typography.SECTION, R.color.tk_ink);
            if (!missing) {
                if (metric.optBoolean("stale")) {
                    line(cell, messages.optString("stale"), Typography.CAPTION, R.color.tk_muted);
                }
                line(cell, sampled, Typography.CAPTION, R.color.tk_muted);
            }
        }
    }

    private String field(JSONObject object, String key) {
        return field(object, key, messages.optString("missing"));
    }

    private String field(JSONObject object, String key, String fallback) {
        Object value = object.opt(key);
        return value instanceof String s && !s.trim().isEmpty() ? s : fallback;
    }

    private void detail(String label, String description, String value) {
        LinearLayout block = section();
        line(block, messages.optString(label), Typography.LABEL, R.color.tk_muted);
        if (label.equals("task") && !description.isEmpty()) {
            line(block, description, Typography.BODY, R.color.tk_ink).setPadding(0, gap, 0, 0);
        }
        line(block, value, Typography.SECTION, R.color.tk_ink).setPadding(0, gap, 0, 0);
        if (label.equals("permit")) {
            line(block, description, Typography.BODY, R.color.tk_ink).setPadding(0, gap, 0, 0);
        }
    }

    private LinearLayout section() {
        if (getChildCount() > 0) {
            View rule = new View(getContext());
            rule.setBackgroundColor(getContext().getColor(R.color.tk_line));
            addView(rule, MATCH_PARENT, 1);
        }
        LinearLayout block = group(this, true);
        GradientDrawable surface = new GradientDrawable();
        surface.setColor(getContext().getColor(R.color.tk_paper));
        surface.setCornerRadius(getResources().getDimension(R.dimen.tk_radius_md));
        block.setBackground(surface);
        block.setPadding(0, inset, 0, inset);
        block.setScreenReaderFocusable(true);
        return block;
    }

    private LinearLayout group(LinearLayout parent, boolean vertical) {
        LinearLayout group = new LinearLayout(getContext());
        group.setOrientation(vertical ? VERTICAL : HORIZONTAL);
        parent.addView(group, MATCH_PARENT, WRAP_CONTENT);
        return group;
    }

    private TextView line(LinearLayout parent, String text, Typography style, int color) {
        TextView view = new TextView(getContext());
        style.applyTo(view);
        view.setText(text);
        view.setTextColor(getContext().getColor(color));
        parent.addView(view, MATCH_PARENT, WRAP_CONTENT);
        return view;
    }
}

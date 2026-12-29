package com.yunobase.tankei.console;

import static android.view.ViewGroup.LayoutParams.MATCH_PARENT;
import static android.view.ViewGroup.LayoutParams.WRAP_CONTENT;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.Configuration;
import android.graphics.Insets;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.Locale;

public final class DesignBaselineActivity extends Activity {
    private SharedPreferences preferences;
    private int mode;
    private LinearLayout content;
    private StatusExamples examples;
    private int small, medium, large;

    @Override
    protected void attachBaseContext(Context base) {
        super.attachBaseContext(base);
        preferences = base.getSharedPreferences("baseline", MODE_PRIVATE);
        mode = preferences.getInt("night", Configuration.UI_MODE_NIGHT_UNDEFINED);
        if (mode != Configuration.UI_MODE_NIGHT_UNDEFINED) {
            Configuration override = new Configuration();
            override.uiMode = mode;
            applyOverrideConfiguration(override);
        }
    }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        small = px(R.dimen.tk_space_sm);
        medium = px(R.dimen.tk_space_md);
        large = px(R.dimen.tk_space_lg);

        ScrollView scroll = new ScrollView(this);
        scroll.setId(R.id.baseline_scroll);
        scroll.setOnApplyWindowInsetsListener((view, insets) -> {
            Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return insets;
        });
        content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setBackgroundColor(getColor(R.color.launcher_base));
        scroll.addView(content, MATCH_PARENT, WRAP_CONTENT);
        addHeader();
        examples = new StatusExamples(this, content, state == null ? 0 : state.getInt("sample"));
        heading(R.string.baseline, Typography.DISPLAY);
        heading(R.string.colors, Typography.SECTION);
        swatch(R.string.background, R.color.tk_bg);
        swatch(R.string.paper, R.color.tk_paper);
        swatch(R.string.accent, R.color.tk_accent);
        swatch(R.string.ink, R.color.tk_ink);
        swatch(R.string.muted, R.color.tk_muted);
        swatch(R.string.action_text, R.color.tk_action_text);

        heading(R.string.typography, Typography.SECTION);
        typeSample(R.string.display, Typography.DISPLAY);
        typeSample(R.string.title, Typography.TITLE);
        typeSample(R.string.section, Typography.SECTION);
        typeSample(R.string.subhead, Typography.SUBHEAD);
        typeSample(R.string.body, Typography.BODY);
        typeSample(R.string.label, Typography.LABEL);
        typeSample(R.string.caption, Typography.CAPTION);

        heading(R.string.spacing, Typography.SECTION);
        ruler("XS", R.dimen.tk_space_xs);
        ruler("SM", R.dimen.tk_space_sm);
        ruler("MD", R.dimen.tk_space_md);
        ruler("LG", R.dimen.tk_space_lg);
        ruler("XL", R.dimen.tk_space_xl);
        ruler("XXL", R.dimen.tk_space_xxl);

        TextView version = text(BuildConfig.VERSION_NAME, Typography.CAPTION, R.color.tk_muted);
        version.setPadding(large, large, large, large);
        content.addView(version);
        setContentView(scroll);
    }

    @Override
    protected void onSaveInstanceState(Bundle state) {
        state.putInt("sample", examples.current());
        super.onSaveInstanceState(state);
    }

    private void addHeader() {
        LinearLayout brand = row();
        int size = px(R.dimen.tk_space_xxl);
        ImageView logo = new ImageView(this);
        logo.setImageResource(R.drawable.brand_logo);
        logo.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        brand.addView(logo, size, size);
        TextView name = text(getString(R.string.app_name), Typography.SUBHEAD, R.color.tk_ink);
        name.setPadding(medium, 0, 0, 0);
        brand.addView(name, new LinearLayout.LayoutParams(0, WRAP_CONTENT, 1));
        brand.setScreenReaderFocusable(false);
        Button preview = new Button(this, null, android.R.attr.borderlessButtonStyle);
        preview.setText(R.string.appearance);
        Typography.LABEL.applyTo(preview);
        preview.setMinHeight(px(R.dimen.tk_touch));
        preview.setPadding(small, 0, small, 0);
        preview.setTextColor(getColor(R.color.tk_action_text));
        preview.setOnClickListener(v -> startActivity(new Intent(this, AppearanceActivity.class)
                .putExtra(AppearanceActivity.NIGHT, mode)));
        brand.addView(preview);
        heading(R.string.device_status, Typography.DISPLAY);
        RadioGroup group = (RadioGroup) getLayoutInflater().inflate(R.layout.theme_switch, content, false);
        for (int i = 0; i < group.getChildCount(); i++) {
            TextView choice = (TextView) group.getChildAt(i);
            Typography.LABEL.applyTo(choice);
            choice.setMinHeight(px(R.dimen.tk_touch));
        }
        group.check(mode == Configuration.UI_MODE_NIGHT_YES ? R.id.dark
                : mode == Configuration.UI_MODE_NIGHT_NO ? R.id.light : R.id.system);
        group.setOnCheckedChangeListener((buttons, id) -> {
            int next = id == R.id.dark ? Configuration.UI_MODE_NIGHT_YES
                    : id == R.id.light ? Configuration.UI_MODE_NIGHT_NO : Configuration.UI_MODE_NIGHT_UNDEFINED;
            if (next != mode) {
                preferences.edit().putInt("night", next).apply();
                recreate();
            }
        });
        content.addView(group);
        Button pairing = new Button(this, null, android.R.attr.borderlessButtonStyle);
        pairing.setId(R.id.pairing);
        pairing.setText(R.string.pairing);
        Typography.BODY.applyTo(pairing);
        pairing.setMinHeight(px(R.dimen.tk_touch));
        pairing.setPadding(large, small, large, small);
        pairing.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        pairing.setTextColor(getColor(R.color.tk_action_text));
        pairing.setOnClickListener(v -> startActivity(new Intent(this, AppearanceActivity.class)
                .putExtra(AppearanceActivity.NIGHT, mode).putExtra(AppearanceActivity.PAIRING, true)));
        content.addView(pairing, MATCH_PARENT, WRAP_CONTENT);
    }

    private void heading(int label, Typography style) {
        TextView title = text(getString(label), style, R.color.tk_ink);
        title.setAccessibilityHeading(true);
        title.setPadding(large, large, large, medium);
        content.addView(title);
    }

    private void swatch(int label, int color) {
        LinearLayout row = row();
        int value = getColor(color);
        GradientDrawable tile = new GradientDrawable();
        tile.setColor(value);
        tile.setCornerRadius(px(R.dimen.tk_space_xs));
        tile.setStroke(1, getColor(R.color.tk_line));
        View sample = new View(this);
        sample.setBackground(tile);
        int size = px(R.dimen.tk_space_xl);
        row.addView(sample, size, size);
        TextView title = text(getString(label), Typography.BODY, R.color.tk_ink);
        title.setPadding(medium, 0, 0, 0);
        details(row, title, String.format(Locale.ROOT, "#%06x", value & 0xFFFFFF));
    }

    private void typeSample(int label, Typography style) {
        details(row(), text(getString(label), style, R.color.tk_ink),
                getString(R.string.type_metrics, units(style.size), units(style.line)));
    }

    private void ruler(String name, int dimension) {
        LinearLayout row = row();
        TextView label = text(name, Typography.LABEL, R.color.tk_ink);
        label.setMinEms(3);
        row.addView(label);
        View bar = new View(this);
        bar.setBackgroundColor(getColor(R.color.tk_action_text));
        row.addView(bar, px(dimension), small);
        TextView value = text(getString(R.string.spacing_value, units(dimension)),
                Typography.LABEL, R.color.tk_muted);
        value.setGravity(Gravity.END | Gravity.CENTER_VERTICAL);
        row.addView(value, new LinearLayout.LayoutParams(0, WRAP_CONTENT, 1));
    }

    private void details(LinearLayout row, TextView label, String value) {
        TextView detail = text(value, Typography.LABEL, R.color.tk_muted);
        detail.setPadding(medium, 0, 0, 0);
        row.addView(label, new LinearLayout.LayoutParams(0, WRAP_CONTENT, 1));
        row.addView(detail);
    }

    private LinearLayout row() {
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setBackgroundColor(getColor(R.color.tk_paper));
        row.setPadding(large, small, large, small);
        row.setMinimumHeight(px(R.dimen.tk_touch));
        row.setScreenReaderFocusable(true);
        content.addView(row, MATCH_PARENT, WRAP_CONTENT);
        return row;
    }

    private TextView text(String value, Typography style, int color) {
        TextView view = new TextView(this);
        style.applyTo(view);
        view.setText(value);
        view.setTextColor(getColor(color));
        view.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
        return view;
    }

    private int px(int dimension) {
        return getResources().getDimensionPixelSize(dimension);
    }

    // Report the token's original sp/dp, not the scaled or rounded display pixels.
    private int units(int dimension) {
        TypedValue value = new TypedValue();
        getResources().getValue(dimension, value, true);
        return Math.round(TypedValue.complexToFloat(value.data));
    }
}

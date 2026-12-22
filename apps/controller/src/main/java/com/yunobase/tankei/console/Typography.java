package com.yunobase.tankei.console;

import android.content.res.Resources;
import android.graphics.Typeface;
import android.util.TypedValue;
import android.widget.TextView;

public enum Typography {
    DISPLAY(R.dimen.tk_size_display, R.dimen.tk_line_display, R.integer.tk_weight_display),
    TITLE(R.dimen.tk_size_title, R.dimen.tk_line_title, R.integer.tk_weight_title),
    SECTION(R.dimen.tk_size_section, R.dimen.tk_line_section, R.integer.tk_weight_section),
    SUBHEAD(R.dimen.tk_size_subhead, R.dimen.tk_line_subhead, R.integer.tk_weight_subhead),
    BODY(R.dimen.tk_size_body, R.dimen.tk_line_body, R.integer.tk_weight_body),
    LABEL(R.dimen.tk_size_label, R.dimen.tk_line_label, R.integer.tk_weight_label),
    CAPTION(R.dimen.tk_size_caption, R.dimen.tk_line_caption, R.integer.tk_weight_caption);

    final int size;
    final int line;
    private final int weight;

    Typography(int size, int line, int weight) {
        this.size = size;
        this.line = line;
        this.weight = weight;
    }

    public void applyTo(TextView view) {
        Resources res = view.getResources();
        view.setTextSize(TypedValue.COMPLEX_UNIT_PX, res.getDimension(size));
        view.setTypeface(Typeface.create(Typeface.DEFAULT, res.getInteger(weight), false));
        view.setLetterSpacing(0);
        view.setLineHeight(res.getDimensionPixelSize(line));
        view.setMinHeight(res.getDimensionPixelSize(line));
    }
}

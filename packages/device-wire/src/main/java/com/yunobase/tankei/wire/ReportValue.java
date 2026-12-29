package com.yunobase.tankei.wire;

/** Convert the two A-11 readings to JSON primitives before serialization. */
public final class ReportValue {
    private ReportValue() {}

    public static Object encode(String name, String value) {
        if ("battery".equals(name)) {
            if (!value.matches("0|[1-9][0-9]?|100")) throw new IllegalArgumentException("battery");
            return Integer.valueOf(value);
        }
        if ("charging".equals(name)) {
            if ("true".equals(value)) return Boolean.TRUE;
            if ("false".equals(value)) return Boolean.FALSE;
            throw new IllegalArgumentException("charging");
        }
        // The generic offline protocol also tests unrecognized string fields and frame size.
        // They aren't authorized metrics in the isolated Core.
        return value;
    }
}

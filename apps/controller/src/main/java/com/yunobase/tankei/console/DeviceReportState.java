package com.yunobase.tankei.console;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;

/** Pure local reducer for an authenticated device's read-only report stream. */
public final class DeviceReportState {
    public enum Connection {
        CONNECTING,
        ONLINE,
        STALE
    }

    public enum ReadingStatus {
        FRESH,
        STALE,
        MISSING
    }

    public static final class Reading {
        public final String value;
        public final long sampledAtMs;

        public Reading(String value, long sampledAtMs) {
            this.value = value;
            this.sampledAtMs = sampledAtMs;
        }

        private boolean missing() {
            return value == null || value.trim().isEmpty() || sampledAtMs < 0;
        }
    }

    public static final class ReadingView {
        public final String value;
        public final long sampledAtMs;
        public final ReadingStatus status;

        private ReadingView(String value, long sampledAtMs, ReadingStatus status) {
            this.value = value;
            this.sampledAtMs = sampledAtMs;
            this.status = status;
        }
    }

    private long generation = -1;
    private long sequence = -1;
    private long lastReceivedAtMs = -1;
    private Map<String, Reading> readings = Collections.emptyMap();

    /**
     * Accept one report only when it advances the authenticated device stream.
     * A new generation starts a new sequence, but an older generation can never
     * overwrite the current snapshot.
     */
    public boolean accept(long nextGeneration, long nextSequence, long receivedAtMs,
            Map<String, Reading> nextReadings) {
        if (nextGeneration < 0 || nextSequence < 0 || receivedAtMs < 0 || nextReadings == null
                || !validReadings(nextReadings)
                || nextGeneration < generation
                || (nextGeneration == generation && nextSequence <= sequence)) {
            return false;
        }
        generation = nextGeneration;
        sequence = nextSequence;
        lastReceivedAtMs = receivedAtMs;
        readings = Collections.unmodifiableMap(new LinkedHashMap<>(nextReadings));
        return true;
    }

    public Connection connectionAt(long nowMs, long staleAfterMs) {
        if (nowMs < 0 || staleAfterMs < 0) return Connection.CONNECTING;
        if (lastReceivedAtMs < 0) return Connection.CONNECTING;
        return nowMs - lastReceivedAtMs > staleAfterMs ? Connection.STALE : Connection.ONLINE;
    }

    public ReadingView readingAt(String label, long nowMs, long staleAfterMs) {
        Reading reading = readings.get(label);
        if (reading == null || reading.missing()) {
            return new ReadingView(null, -1, ReadingStatus.MISSING);
        }
        ReadingStatus status = nowMs >= 0 && staleAfterMs >= 0
                && nowMs - reading.sampledAtMs > staleAfterMs
                ? ReadingStatus.STALE : ReadingStatus.FRESH;
        return new ReadingView(reading.value, reading.sampledAtMs, status);
    }

    public long generation() {
        return generation;
    }

    public long sequence() {
        return sequence;
    }

    public Map<String, Reading> snapshot() {
        return readings;
    }

    private boolean validReadings(Map<String, Reading> candidate) {
        for (Map.Entry<String, Reading> entry : candidate.entrySet()) {
            if (entry.getKey() == null || entry.getKey().trim().isEmpty() || entry.getValue() == null) {
                return false;
            }
        }
        return true;
    }
}

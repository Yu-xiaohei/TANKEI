package com.yunobase.tankei.console;

import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Objects;

/** Pure local reducer for an authenticated device's read-only report stream. */
public final class DeviceReportState {
    private static final long MAX_COUNTER = 9_007_199_254_740_991L;

    public enum Connection {
        CONNECTING,
        ONLINE,
        STALE,
        DISCONNECTED,
        REVOKED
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

    private final String expectedDeviceId;
    private Connection connection = Connection.CONNECTING;
    private long generation = -1;
    private long sequence = -1;
    private long lastReceivedAtMs = -1;
    private Map<String, Reading> readings = Collections.emptyMap();
    private final Map<String, Long> sampleTimes = new LinkedHashMap<>();

    public DeviceReportState() {
        expectedDeviceId = null;
    }

    public DeviceReportState(String expectedDeviceId) {
        if (expectedDeviceId == null || expectedDeviceId.isBlank()) throw new IllegalArgumentException("device id");
        this.expectedDeviceId = expectedDeviceId;
    }

    /** Already scoped to one authenticated stream. */
    public boolean accept(long nextGeneration, long nextSequence, long receivedAtMs,
            Map<String, Reading> nextReadings) {
        return acceptSnapshot(expectedDeviceId, nextGeneration, nextSequence, Connection.ONLINE,
                receivedAtMs, nextReadings);
    }

    /** Full authorized projection. Sequence zero has no receipt, including on reconnect. */
    public boolean acceptSnapshot(String deviceId, long nextGeneration, long nextSequence,
            Connection link, long receivedAtMs, Map<String, Reading> nextReadings) {
        if (!Objects.equals(expectedDeviceId, deviceId) || connection == Connection.REVOKED) return false;
        if (link == Connection.REVOKED) {
            revoke();
            return true;
        }
        if (link == null || nextReadings == null
                || nextGeneration < 1 || nextGeneration > MAX_COUNTER || nextGeneration < generation
                || nextSequence < 0 || nextSequence > MAX_COUNTER) {
            return false;
        }
        if (nextSequence == 0) {
            if (receivedAtMs != -1 || (link != Connection.CONNECTING && link != Connection.DISCONNECTED)) {
                return false;
            }
        } else if (link == Connection.CONNECTING || receivedAtMs < 0 || receivedAtMs < lastReceivedAtMs) {
            return false;
        }
        if (nextGeneration == generation) {
            if (connection == Connection.DISCONNECTED || nextSequence < sequence) return false;
            // Timeout and transport close do not themselves consume a sequence.
            if (nextSequence == sequence) {
                if (sequence > 0 && receivedAtMs != lastReceivedAtMs) return false;
                if (link != Connection.DISCONNECTED
                        && !(link == Connection.STALE && connection == Connection.ONLINE)) return false;
            }
        }
        if (!validReadings(nextReadings, receivedAtMs,
                nextGeneration == generation && nextSequence == sequence)) return false;
        connection = link;
        generation = nextGeneration;
        sequence = nextSequence;
        if (receivedAtMs >= 0) lastReceivedAtMs = receivedAtMs;
        readings = Collections.unmodifiableMap(new LinkedHashMap<>(nextReadings));
        readings.forEach((name, reading) -> {
            if (reading.sampledAtMs >= 0) sampleTimes.put(name, reading.sampledAtMs);
        });
        return true;
    }

    /** End this selection permanently. A new grant needs its own state. */
    public void revoke() {
        connection = Connection.REVOKED;
        generation = sequence = lastReceivedAtMs = -1;
        readings = Collections.emptyMap();
        sampleTimes.clear();
    }

    public Connection connectionAt(long nowMs, long staleAfterMs) {
        if (connection != Connection.ONLINE) return connection;
        return nowMs < lastReceivedAtMs || staleAfterMs < 0 || nowMs - lastReceivedAtMs > staleAfterMs
                ? Connection.STALE : Connection.ONLINE;
    }

    public ReadingView readingAt(String label, long nowMs, long staleAfterMs) {
        Reading reading = readings.get(label);
        if (reading == null || reading.missing()) {
            return new ReadingView(null, -1, ReadingStatus.MISSING);
        }
        ReadingStatus status = connection != Connection.ONLINE || nowMs < lastReceivedAtMs || nowMs < reading.sampledAtMs
                || staleAfterMs < 0 || nowMs - reading.sampledAtMs > staleAfterMs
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

    private boolean validReadings(Map<String, Reading> candidate, long receivedAtMs, boolean sameFrame) {
        for (Map.Entry<String, Reading> entry : candidate.entrySet()) {
            if (entry.getKey() == null || entry.getKey().trim().isEmpty() || entry.getValue() == null) {
                return false;
            }
            Reading next = entry.getValue();
            Reading previous = readings.get(entry.getKey());
            if (sameFrame && (previous == null || previous.sampledAtMs != next.sampledAtMs
                    || !Objects.equals(previous.value, next.value))) return false;
            if ((receivedAtMs >= 0 && next.sampledAtMs > receivedAtMs)
                    || (next.sampledAtMs >= 0
                    && next.sampledAtMs < sampleTimes.getOrDefault(entry.getKey(), -1L))) return false;
        }
        return true;
    }
}

package com.yunobase.tankei.controlled;

import android.util.Base64;

import org.json.JSONException;
import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.time.Instant;
import java.time.format.DateTimeFormatter;
import java.util.Map;
import java.util.UUID;
import java.util.regex.Pattern;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/**
 * Strict local frame builder for the N8P controlled endpoint.
 *
 * This class deliberately has no socket, scheduler, accessibility service or
 * remote-action method. It only serializes the approved read-only protocol
 * boundary so the network and permission layers can be added separately.
 */
public final class ControlledDeviceReportClient {
    private static final Pattern DEVICE_ID = Pattern.compile("device-[a-z0-9]{1,32}");
    private static final Pattern SECRET = Pattern.compile("[A-Za-z0-9_-]{43}");
    private static final SecureRandom RANDOM = new SecureRandom();

    private final String deviceId;
    private final String bindingRef;
    private final long generation;
    private final byte[] secretDigest;
    private long sequence;

    public ControlledDeviceReportClient(String deviceId, String bindingRef,
                                        long generation, String secret) {
        if (deviceId == null || !DEVICE_ID.matcher(deviceId).matches()
                || !validBindingRef(bindingRef) || generation < 1
                || secret == null || !SECRET.matcher(secret).matches()) {
            throw new IllegalArgumentException("invalid device identity");
        }
        this.deviceId = deviceId;
        this.bindingRef = bindingRef;
        this.generation = generation;
        this.secretDigest = sha256(secret.getBytes(StandardCharsets.UTF_8));
    }

    public synchronized String connectFrame() {
        String nonce = randomNonce();
        JSONObject frame = new JSONObject();
        try {
            frame.put("binding_ref", bindingRef);
            frame.put("device_id", deviceId);
            frame.put("generation", generation);
            frame.put("nonce", nonce);
            frame.put("signature", sign(deviceId + "|" + generation + "|" + nonce));
            return frame.toString();
        } catch (JSONException error) {
            throw new IllegalStateException("cannot build connect frame", error);
        }
    }

    public synchronized String heartbeatFrame() {
        return sequenceFrame("heartbeat", null);
    }

    public synchronized String reportFrame(Map<String, Reading> metrics) {
        if (metrics == null) throw new IllegalArgumentException("metrics required");
        JSONObject values = new JSONObject();
        try {
            for (Map.Entry<String, Reading> entry : metrics.entrySet()) {
                if (entry.getKey() == null || entry.getKey().trim().isEmpty()
                        || entry.getValue() == null) {
                    throw new IllegalArgumentException("invalid metric");
                }
                Reading reading = entry.getValue();
                JSONObject sample = new JSONObject();
                sample.put("value", reading.value);
                sample.put("sampled_at", DateTimeFormatter.ISO_INSTANT.format(
                        Instant.ofEpochMilli(reading.sampledAtMs)));
                values.put(entry.getKey(), sample);
            }
        } catch (JSONException error) {
            throw new IllegalStateException("cannot build report frame", error);
        }
        return sequenceFrame("report", values);
    }

    public synchronized long sequence() {
        return sequence;
    }

    public static final class Reading {
        public final String value;
        public final long sampledAtMs;

        public Reading(String value, long sampledAtMs) {
            if (value == null || sampledAtMs < 0) {
                throw new IllegalArgumentException("invalid reading");
            }
            this.value = value;
            this.sampledAtMs = sampledAtMs;
        }
    }

    private String sequenceFrame(String kind, JSONObject metrics) {
        JSONObject frame = new JSONObject();
        try {
            frame.put("kind", kind);
            frame.put("device_id", deviceId);
            frame.put("generation", generation);
            frame.put("seq", ++sequence);
            if (metrics != null) frame.put("metrics", metrics);
            return frame.toString();
        } catch (JSONException error) {
            throw new IllegalStateException("cannot build stream frame", error);
        }
    }

    private String sign(String canonical) {
        try {
            Mac mac = Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(secretDigest, "HmacSHA256"));
            return hex(mac.doFinal(canonical.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception error) {
            throw new IllegalStateException("cannot sign frame", error);
        }
    }

    private static String randomNonce() {
        byte[] bytes = new byte[24];
        RANDOM.nextBytes(bytes);
        return Base64.encodeToString(bytes, Base64.URL_SAFE | Base64.NO_WRAP | Base64.NO_PADDING);
    }

    private static byte[] sha256(byte[] input) {
        try {
            return MessageDigest.getInstance("SHA-256").digest(input);
        } catch (NoSuchAlgorithmException error) {
            throw new IllegalStateException("sha256 unavailable", error);
        }
    }

    private static boolean validBindingRef(String value) {
        if (value == null) return false;
        try {
            UUID parsed = UUID.fromString(value);
            return parsed.getMostSignificantBits() != 0 || parsed.getLeastSignificantBits() != 0;
        } catch (IllegalArgumentException error) {
            return false;
        }
    }

    private static String hex(byte[] bytes) {
        StringBuilder output = new StringBuilder(bytes.length * 2);
        for (byte value : bytes) output.append(String.format("%02x", value & 0xff));
        return output.toString();
    }
}

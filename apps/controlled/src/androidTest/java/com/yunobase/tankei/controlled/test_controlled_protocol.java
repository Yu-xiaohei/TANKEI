package com.yunobase.tankei.controlled;

import android.app.Activity;
import android.app.Instrumentation;
import android.os.Bundle;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.LinkedHashMap;
import java.util.Map;

// Platform-only runner for the isolated controlled-endpoint protocol boundary.
public final class test_controlled_protocol extends Instrumentation {
    @Override
    public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        start();
    }

    @Override
    public void onStart() {
        Bundle results = new Bundle();
        try {
            checkFrames();
            checkRejections();
            results.putString("stream",
                    "PASS: controlled endpoint strict frames and rejection boundaries\n");
        } catch (Throwable error) {
            results.putString("error", android.util.Log.getStackTraceString(error));
        }
        finish(results.containsKey("error") ? Activity.RESULT_CANCELED : Activity.RESULT_OK, results);
    }

    private void checkFrames() {
        final String secret = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_-abcde";
        ControlledDeviceReportClient client = new ControlledDeviceReportClient(
                "device-n8p01", "11111111-1111-4111-8111-111111111111", 3, secret);
        try {
            JSONObject connect = new JSONObject(client.connectFrame());
            check(connect.length() == 5, "connect fields");
            check("device-n8p01".equals(connect.getString("device_id")), "device id");
            check(connect.getLong("generation") == 3, "generation");
            check(connect.getString("nonce").length() >= 16, "nonce");
            check(connect.getString("signature").matches("[0-9a-f]{64}"), "signature");

            JSONObject heartbeat = new JSONObject(client.heartbeatFrame());
            check("heartbeat".equals(heartbeat.getString("kind")), "heartbeat kind");
            check(heartbeat.getLong("seq") == 1, "heartbeat seq");

            Map<String, ControlledDeviceReportClient.Reading> readings = new LinkedHashMap<>();
            readings.put("battery", new ControlledDeviceReportClient.Reading("0", 1_000));
            JSONObject report = new JSONObject(client.reportFrame(readings));
            check("report".equals(report.getString("kind")), "report kind");
            check(report.getLong("seq") == 2, "report seq");
            JSONObject battery = report.getJSONObject("metrics").getJSONObject("battery");
            check("0".equals(battery.getString("value")), "zero metric");
            check("1970-01-01T00:00:01Z".equals(battery.getString("sampled_at")),
                    "UTC sampled time");
            check(client.sequence() == 2, "sequence accessor");
        } catch (JSONException error) {
            throw new AssertionError("invalid generated frame", error);
        }
    }

    private void checkRejections() {
        final String secret = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_-abcde";
        expectIllegalArgument(() -> new ControlledDeviceReportClient(
                "not-a-device", "11111111-1111-4111-8111-111111111111", 1, secret),
                "invalid device id");
        expectIllegalArgument(() -> new ControlledDeviceReportClient(
                "device-n8p01", "00000000-0000-0000-0000-000000000000", 1, secret),
                "zero binding");
        expectIllegalArgument(() -> new ControlledDeviceReportClient(
                "device-n8p01", "11111111-1111-4111-8111-111111111111", 0, secret),
                "invalid generation");
        expectIllegalArgument(() -> new ControlledDeviceReportClient(
                "device-n8p01", "11111111-1111-4111-8111-111111111111", 1, "short"),
                "invalid secret");
        ControlledDeviceReportClient client = new ControlledDeviceReportClient(
                "device-n8p01", "11111111-1111-4111-8111-111111111111", 1, secret);
        expectIllegalArgument(() -> client.reportFrame(null), "missing metrics");
        expectIllegalArgument(() -> new ControlledDeviceReportClient.Reading(null, 1),
                "missing reading");
        expectIllegalArgument(() -> new ControlledDeviceReportClient.Reading("0", -1),
                "negative sample time");
    }

    private void expectIllegalArgument(Runnable action, String reason) {
        try {
            action.run();
            throw new AssertionError(reason);
        } catch (IllegalArgumentException expected) {
            // Expected rejection.
        }
    }

    private void check(boolean passed, String reason) {
        if (!passed) throw new AssertionError(reason);
    }
}

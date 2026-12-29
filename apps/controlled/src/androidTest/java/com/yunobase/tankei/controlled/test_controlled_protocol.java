package com.yunobase.tankei.controlled;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.TextView;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.IOException;
import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

// Platform-only runner for the isolated controlled-endpoint protocol boundary.
public final class test_controlled_protocol extends Instrumentation {
    private static final String SECRET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_-abcde";
    private static final String BINDING = "11111111-1111-4111-8111-111111111111";
    private static final long MAX_SAFE = 9_007_199_254_740_991L;
    private String probe;

    @Override
    public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        probe = arguments == null ? null : arguments.getString("binding_probe");
        start();
    }

    @Override
    public void onStart() {
        Bundle results = new Bundle();
        try {
            waitForIdleSync();
            if (probe != null) {
                test_device_binding.probe(getTargetContext(), probe);
                results.putString("stream", "PASS: isolated binding probe " + probe + "\n");
            } else {
                checkIsolatedReporting();
                test_device_binding.run(getTargetContext());
                checkLocalStop();
                results.putString("stream",
                        "PASS: strict frames, UTF-8 size, sequence, stop, storage failure and reopen, "
                                + "QR/manual, Android Keystore, claim recovery, binding recovery, revocation and stop receipts\n");
            }
        } catch (Throwable error) {
            results.putString("error", android.util.Log.getStackTraceString(error));
        }
        finish(results.containsKey("error") ? Activity.RESULT_CANCELED : Activity.RESULT_OK, results);
    }

    private void checkIsolatedReporting() throws IOException, ReflectiveOperationException {
        File directory = Files.createTempDirectory(getTargetContext().getCacheDir().toPath(),
                "test_controlled_stop_").toFile();
        File marker = new File(directory, "stop");
        try {
            LocalStop stop = new LocalStop(marker, () -> true);
            checkFrames(stop);
            checkRejections(stop);
            checkStrictBoundaries(stop);
            ControlledDeviceReportClient existing = client(stop, 1);
            existing.heartbeatFrame();
            Map<String, ControlledDeviceReportClient.Reading> interrupted = new LinkedHashMap<>() {
                @Override public Set<Map.Entry<String, ControlledDeviceReportClient.Reading>> entrySet() {
                    stop.stop();
                    return super.entrySet();
                }
            };
            interrupted.put("battery", new ControlledDeviceReportClient.Reading("0", 1_000));
            expectStopped(() -> existing.reportFrame(interrupted), "stop during serialization");
            check(existing.sequence() == 1, "interrupted report consumed seq");
            check(stop.state() == LocalStop.State.STOPPED, "local stop did not persist");
            check(stop.stop() == LocalStop.State.STOPPED, "repeat stop must be idempotent");
            checkBlocked(existing, "existing connection");
            checkBlocked(client(stop, 2), "new generation");
            checkBlocked(client(new LocalStop(marker, () -> true), 3), "process restart");
            Files.write(marker.toPath(), new byte[]{1});
            LocalStop corrupt = new LocalStop(marker, () -> true);
            check(corrupt.state() == LocalStop.State.UNVERIFIED, "corrupt state trusted");
            checkBlocked(client(corrupt, 4), "corrupt state");
            File badPath = new File(marker, "inaccessible");
            LocalStop unavailable = new LocalStop(badPath, () -> true);
            check(unavailable.stop() == LocalStop.State.UNVERIFIED, "false durable stop");
            checkBlocked(client(unavailable, 5), "stop write failed");
            checkBlocked(client(new LocalStop(badPath, () -> true), 6), "unreadable state");
        } finally {
            Files.deleteIfExists(marker.toPath());
            Files.delete(directory.toPath());
        }
    }

    private static ControlledDeviceReportClient client(LocalStop stop, long generation) {
        return new ControlledDeviceReportClient("device-n8p01", BINDING, generation, SECRET, stop);
    }

    private void checkStrictBoundaries(LocalStop stop) throws ReflectiveOperationException {
        List<String> accepted = new ArrayList<>();
        for (String invalid : new String[]{"1-1-1-1-1", "AAAAAAAA-1111-4111-8111-111111111111"}) {
            rejectOrRecord(accepted, () -> new ControlledDeviceReportClient(
                    "device-n8p01", invalid, 1, SECRET), "non-canonical UUID");
        }
        rejectOrRecord(accepted, () -> new ControlledDeviceReportClient(
                "device-n8p01", BINDING, MAX_SAFE + 1, SECRET), "generation overflow");
        ControlledDeviceReportClient client = client(stop, MAX_SAFE);
        for (String name : new String[]{"Battery", "1level", "a-b", fill('x', 33)}) {
            rejectOrRecord(accepted, () -> client.reportFrame(sample(name, "1")), "invalid name");
        }
        rejectOrRecord(accepted, () -> client.reportFrame(sample("battery", "\ud800")),
                "unpaired surrogate");
        for (String bad : new String[]{"101", "-1", "000", "3.0", "5%"}) {
            rejectOrRecord(accepted, () -> client.reportFrame(sample("battery", bad)), "bad battery");
        }
        rejectOrRecord(accepted, () -> client.reportFrame(sample("charging", "1")), "bad charging");
        rejectOrRecord(accepted, () -> client.reportFrame(Collections.singletonMap("battery",
                new ControlledDeviceReportClient.Reading("0", 253_402_300_800_000L))),
                "out-of-range UTC year");
        if (client.sequence() != 0) accepted.add("invalid metrics consumed seq");
        String name = fill('a', 32);
        int bytes = client.reportFrame(sample(name, "")).getBytes(StandardCharsets.UTF_8).length;
        String limit = fill('x', 8192 - bytes - 3) + "电";
        check(client.reportFrame(sample(name, limit)).getBytes(StandardCharsets.UTF_8).length
                == 8192, "exact 8192 byte limit");
        long previous = client.sequence();
        rejectOrRecord(accepted, () -> client.reportFrame(sample(name, limit + "x")),
                "8193 UTF-8 bytes");
        if (client.sequence() != previous) accepted.add("oversize report consumed seq");
        Field sequence = ControlledDeviceReportClient.class.getDeclaredField("sequence");
        sequence.setAccessible(true);
        sequence.setLong(client, MAX_SAFE - 1);
        client.heartbeatFrame();
        check(client.sequence() == MAX_SAFE, "max seq must be accepted");
        try {
            client.reportFrame(sample("battery", "0"));
            accepted.add("seq overflow");
        } catch (IllegalStateException expected) {
            check(client.sequence() == MAX_SAFE, "seq advanced after overflow");
        }
        check(accepted.isEmpty(), "unexpected protocol acceptance " + accepted);
    }

    private static void rejectOrRecord(List<String> accepted, Runnable action, String reason) {
        try {
            action.run();
            accepted.add(reason);
        } catch (IllegalArgumentException expected) {
            // Continue exercising the remaining independent boundaries.
        }
    }

    private static String fill(char value, int length) {
        char[] chars = new char[length];
        Arrays.fill(chars, value);
        return new String(chars);
    }

    private static Map<String, ControlledDeviceReportClient.Reading> sample(String name, String value) {
        return Collections.singletonMap(name, new ControlledDeviceReportClient.Reading(value, 1_000));
    }

    private void checkLocalStop() {
        ControlledDeviceReportClient client = new ControlledDeviceReportClient(
                "device-n8p01", BINDING, 3, SECRET);
        Intent launch = getTargetContext().getPackageManager()
                .getLaunchIntentForPackage(getTargetContext().getPackageName());
        check(launch != null, "missing local emergency stop launcher");
        checkBlocked(client, "unprovisioned device");
        boolean previouslyStopped = ControlledApplication.localStop().state() == LocalStop.State.STOPPED;
        launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK);
        for (int pass = 0; pass < 2; pass++) {
            Activity activity = startActivitySync(launch);
            waitForIdleSync();
            Bundle outcome = new Bundle();
            boolean reopened = pass == 1;
            runOnMainSync(() -> {
                try {
                    View root = activity.findViewById(android.R.id.content);
                    Button button = root.findViewById(R.id.stop_action);
                    check(button != null, "missing emergency stop action");
                    check(button.getHeight() >= 48 * activity.getResources()
                            .getDisplayMetrics().density, "stop target smaller than 48dp");
                    if (!reopened && !previouslyStopped) {
                        check(button.isEnabled(), "stop must be reachable before the first press");
                        check(text(root).contains("本机离线"), "initial offline status");
                        check("本机急停".contentEquals(button.getText()), "wrong stop action");
                        check(button.performClick(), "stop click not handled");
                    }
                    check(!button.isEnabled(), "stop must stay latched");
                    String content = text(root);
                    check(content.contains("本机已暂停"), "missing local stop result");
                    check(content.contains("未绑定") && content.contains("未连接"),
                            "must stay unbound and disconnected");
                    check(content.contains("未确认"), "must not claim remote acknowledgement");
                } catch (Throwable error) {
                    outcome.putString("error", android.util.Log.getStackTraceString(error));
                } finally {
                    activity.finish();
                }
            });
            waitForIdleSync();
            check(!outcome.containsKey("error"), outcome.getString("error"));
            checkBlocked(client, "stopped device");
        }
    }

    private static String text(View view) {
        if (view instanceof TextView label) return label.getText().toString();
        StringBuilder result = new StringBuilder();
        if (view instanceof ViewGroup group) {
            for (int i = 0; i < group.getChildCount(); i++) {
                result.append(text(group.getChildAt(i)));
            }
        }
        return result.toString();
    }

    private void checkBlocked(ControlledDeviceReportClient client, String reason) {
        long previous = client.sequence();
        expectStopped(client::connectFrame, reason + " connect");
        expectStopped(client::heartbeatFrame, reason + " heartbeat");
        expectStopped(() -> client.reportFrame(Collections.emptyMap()), reason + " report");
        check(previous == client.sequence(), "rejection consumed sequence");
    }

    private void expectStopped(Runnable action, String reason) {
        try {
            action.run();
            throw new AssertionError("unexpected frame for " + reason);
        } catch (IllegalStateException expected) {
            check("local reporting blocked".equals(expected.getMessage()), "wrong rejection");
        }
    }

    private void checkFrames(LocalStop stop) {
        ControlledDeviceReportClient client = client(stop, 3);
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
            readings.put("charging", new ControlledDeviceReportClient.Reading("false", 1_000));
            JSONObject report = new JSONObject(client.reportFrame(readings));
            check("report".equals(report.getString("kind")), "report kind");
            check(report.getLong("seq") == 2, "report seq");
            JSONObject battery = report.getJSONObject("metrics").getJSONObject("battery");
            check(Integer.valueOf(0).equals(battery.get("value")), "numeric zero metric");
            check(Boolean.FALSE.equals(report.getJSONObject("metrics").getJSONObject("charging")
                    .get("value")), "boolean charging metric");
            check("1970-01-01T00:00:01Z".equals(battery.getString("sampled_at")),
                    "UTC sampled time");
            check(client.sequence() == 2, "sequence accessor");
        } catch (JSONException error) {
            throw new AssertionError("invalid generated frame", error);
        }
    }

    private void checkRejections(LocalStop stop) {
        expectIllegalArgument(() -> new ControlledDeviceReportClient(
                "not-a-device", BINDING, 1, SECRET),
                "invalid device id");
        expectIllegalArgument(() -> new ControlledDeviceReportClient(
                "device-n8p01", "00000000-0000-0000-0000-000000000000", 1, SECRET),
                "zero binding");
        expectIllegalArgument(() -> new ControlledDeviceReportClient(
                "device-n8p01", BINDING, 0, SECRET),
                "invalid generation");
        expectIllegalArgument(() -> new ControlledDeviceReportClient(
                "device-n8p01", BINDING, 1, "short"),
                "invalid secret");
        ControlledDeviceReportClient client = client(stop, 1);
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

package com.yunobase.tankei.console;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.HashMap;
import java.util.Map;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;

// Platform-only runner: exercise the installed Activity and actual native text nodes.
public final class test_device_summary extends Instrumentation {
    @Override public void onCreate(Bundle args) {
        super.onCreate(args);
        start();
    }

    @Override public void onStart() {
        Bundle results = new Bundle();
        try {
            checkReportState();
            checkDeviceFrames();
            checkDeviceFrameRejections();
        } catch (Throwable error) {
            results.putString("error", android.util.Log.getStackTraceString(error));
            finish(Activity.RESULT_CANCELED, results);
            return;
        }
        Activity activity = startActivitySync(new Intent(getTargetContext(), DesignBaselineActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK));
        waitForIdleSync();
        runOnMainSync(() -> {
            try {
                DeviceSummaryView view = activity.findViewById(R.id.device_summary);
                check(view != null, "Missing native device summary");
                Map<String, JSONObject> items = new HashMap<>();
                JSONArray samples = StatusExamples.read(activity).getJSONArray("samples");
                for (int i = 0; i < samples.length(); i++) {
                    JSONObject sample = samples.getJSONObject(i);
                    String id = sample.getString("id");
                    items.put(id, sample);
                    long request = view.select(sample);
                    view.accept(request, sample.optJSONObject("device"));
                    String content = text(view);
                    switch (id) {
                        case "expired" -> contains(content, "备用机", "在线", "20:30:12", "暂不可执行", "执行许可已过期", "尚未执行");
                        case "saving" -> contains(content, "在线", "20:26:00", "20:31:00", "暂无任务");
                        case "missingReceipt" -> contains(content, "连接中断", "操作已开始", "结果待核对", "已过期", "20:28:03");
                        case "completed" -> contains(content, "离线", "已完成", "已核实成功");
                        case "partial" -> contains(content, "测试机", "64%", "未获取", "31.2 °C", "已过期", "20:15:00");
                        case "loading" -> check(content.equals("正在读取设备状态"), id);
                        case "empty" -> check(content.equals("暂无已绑定设备"), id);
                        case "revoked" -> check(content.equals("暂无查看权限"), id);
                        case "signedOut" -> check(content.equals("已退出登录"), id);
                        default -> throw new AssertionError(id);
                    }
                }
                check(items.size() == 9, "Missing scenarios");
                JSONObject a = items.get("expired"), b = items.get("partial");
                JSONObject old = a.getJSONObject("device");
                long late = view.select(a);
                long next = view.select(b);
                view.accept(next, old);
                check(text(view).equals("正在读取设备状态"), "Wrong device accepted");
                view.accept(next, b.getJSONObject("device"));
                view.accept(late, old);
                check(!text(view).contains("备用机") && text(view).contains("测试机"), "Stale response");
                for (String id : new String[]{"revoked", "signedOut"}) {
                    long pending = view.select(a);
                    view.select(items.get(id));
                    view.accept(pending, old);
                    check(text(view).equals(id.equals("revoked") ? "暂无查看权限" : "已退出登录"), id);
                }
                old.getJSONObject("task").remove("outcome");
                old.remove("permit");
                old.getJSONArray("metrics").getJSONObject(0).remove("sampled");
                view.accept(view.select(a), old);
                contains(text(view), "执行条件未知", "结果未知", "未获取");
                old.getJSONObject("task").put("visible", false);
                view.accept(view.select(a), old);
                check(!text(view).contains("同步日程"), "Hidden task");
                a.remove("access");
                view.accept(view.select(a), old);
                check(text(view).equals("暂无查看权限"), "Access must be explicit");
            } catch (Throwable error) {
                results.putString("error", android.util.Log.getStackTraceString(error));
            }
        });
        try {
            if (!results.containsKey("error")) {
                checkPairingPreview(activity);
                results.putString("stream", "PASS: 9 native scenarios + strict device frames, late responses, "
                        + "missing fields, access and report boundaries, offline pairing WebView\n");
            }
        } catch (Throwable error) {
            results.putString("error", android.util.Log.getStackTraceString(error));
        } finally {
            runOnMainSync(activity::finish);
        }
        finish(results.containsKey("error") ? Activity.RESULT_CANCELED : Activity.RESULT_OK, results);
    }

    private void checkPairingPreview(Activity home) throws InterruptedException {
        ActivityMonitor monitor = addMonitor(AppearanceActivity.class.getName(), null, false);
        Activity preview = null;
        try {
            View entry = home.findViewById(R.id.pairing);
            check(entry != null, "Missing pairing entry");
            runOnMainSync(entry::performClick);
            preview = waitForMonitorWithTimeout(monitor, 10_000);
            check(preview != null, "Missing pairing activity");
            WebView web = preview.findViewById(R.id.preview_browser);
            check(web != null, "No WebView");
            long deadline = android.os.SystemClock.uptimeMillis() + 12_000;
            AtomicBoolean visible = new AtomicBoolean();
            while (true) {
                runOnMainSync(() -> visible.set(web.isShown() && web.getWidth() > 0 && web.getHeight() > 0));
                if (visible.get() && "true".equals(evaluate(web,
                        "document.readyState === 'complete' && window.__ready === true"))) break;
                check(android.os.SystemClock.uptimeMillis() < deadline, "Pairing page did not become visible");
                android.os.SystemClock.sleep(50);
            }
            AtomicBoolean offline = new AtomicBoolean();
            AtomicReference<String> url = new AtomicReference<>();
            runOnMainSync(() -> {
                offline.set(web.getSettings().getBlockNetworkLoads() && !web.getSettings().getAllowFileAccess());
                url.set(web.getUrl());
            });
            check(offline.get(), "Unexpected network or file access");
            check(url.get().contains("/apps/web/alpha/pairing.html"), "Wrong preview");
            check("true".equals(evaluate(web, """
                    (() => {
                      const el = id => document.getElementById(id);
                      if (!el('confirm').disabled || el('device-name').textContent !== 'N8P') return false;
                      el('matched').click();
                      el('confirm').click();
                      return el('state-badge').textContent === '已确认'
                         && el('link-state').textContent === '未连接'
                         && el('permission').textContent === '未授予'
                         && [...document.images].every(image => image.naturalWidth > 0);
                    })()
                    """)), "Incorrect pairing confirmation or missing image");
        } finally {
            removeMonitor(monitor);
            if (preview != null) runOnMainSync(preview::finish);
        }
    }

    private String evaluate(WebView web, String script) throws InterruptedException {
        AtomicReference<String> result = new AtomicReference<>();
        CountDownLatch latch = new CountDownLatch(1);
        runOnMainSync(() -> web.evaluateJavascript(script, value -> {
            result.set(value);
            latch.countDown();
        }));
        check(latch.await(5, TimeUnit.SECONDS), "WebView timeout");
        return result.get();
    }

    private void checkReportState() {
        DeviceReportState state = new DeviceReportState();
        Map<String, DeviceReportState.Reading> readings = new HashMap<>();
        readings.put("battery", new DeviceReportState.Reading("0", 1_000));
        check(state.accept(1, 1, 1_000, readings), "Initial report");
        check(state.connectionAt(1_500, 1_000) == DeviceReportState.Connection.ONLINE, "Online state");
        check(state.connectionAt(2_001, 1_000) == DeviceReportState.Connection.STALE, "Stale state");
        DeviceReportState.ReadingView zero = state.readingAt("battery", 1_500, 1_000);
        check(zero.status == DeviceReportState.ReadingStatus.FRESH && "0".equals(zero.value), "Zero is valid");
        check(state.readingAt("missing", 1_500, 1_000).status == DeviceReportState.ReadingStatus.MISSING,
                "Missing reading");
        check(!state.accept(1, 1, 1_100, readings), "Duplicate sequence");
        check(!state.accept(0, 9, 1_100, readings), "Old generation");
        check(!state.accept(2, 0, 2_100, Collections.emptyMap()), "A connection is not a heartbeat");
        check(!state.accept(1, 2, 1_100, Map.of("battery", new DeviceReportState.Reading("12", 999))),
                "An older sample must not replace the latest value");
        check(!state.accept(2, 1, 1_100, Map.of("battery", new DeviceReportState.Reading("12", 999))),
                "A reconnect must not roll back the sample");
        check(!state.accept(1, 2, 999, Collections.emptyMap()), "Receive time rollback");
        check(!state.accept(1, 2, 1_100, Map.of("battery", new DeviceReportState.Reading("12", 1_101))),
                "Sample after receipt");
        check(state.sequence() == 1 && "0".equals(state.snapshot().get("battery").value),
                "Rejected reports must not advance state");
        check(state.connectionAt(999, 1_000) != DeviceReportState.Connection.ONLINE, "Clock rollback");
        check(state.readingAt("battery", 999, 1_000).status == DeviceReportState.ReadingStatus.STALE,
                "Future receipt is not fresh");
        check(state.readingAt("battery", 1_000, -1).status == DeviceReportState.ReadingStatus.STALE,
                "Unknown expiry is not fresh");
        check(state.connectionAt(301_000, 300_000) == DeviceReportState.Connection.ONLINE,
                "Power-saving heartbeat deadline");
        check(state.connectionAt(301_001, 300_000) == DeviceReportState.Connection.STALE,
                "Power-saving heartbeat expired");
        check(state.readingAt("battery", 301_000, 1_000).status == DeviceReportState.ReadingStatus.STALE,
                "Sample and heartbeat expire independently");
        DeviceReportState bounds = new DeviceReportState();
        long max = 9_007_199_254_740_991L;
        for (long invalid : new long[] {-1, 0, max + 1, Long.MAX_VALUE}) {
            check(!bounds.accept(invalid, 1, 1_000, readings), "Invalid generation");
            check(!bounds.accept(1, invalid, 1_000, readings), "Invalid sequence");
        }
        check(bounds.accept(max, max, 1_000, readings), "Maximum safe generation and sequence");
        checkReportTransitions(readings);
    }

    private void checkReportTransitions(Map<String, DeviceReportState.Reading> readings) {
        String id = "device-n8p";
        DeviceReportState state = new DeviceReportState(id);
        check(!state.acceptSnapshot("device-other", 1, 3, DeviceReportState.Connection.ONLINE,
                1_000, readings), "Wrong target");
        check(state.acceptSnapshot(id, 1, 3, DeviceReportState.Connection.ONLINE,
                1_000, readings), "Current target");
        check(!state.acceptSnapshot(id, 1, 3, DeviceReportState.Connection.DISCONNECTED,
                1_000, Map.of("battery", new DeviceReportState.Reading("99", 1_000))),
                "Disconnect cannot rewrite an existing reading");
        check(state.acceptSnapshot(id, 1, 3, DeviceReportState.Connection.STALE,
                1_000, readings), "Timeout without new report");
        check(state.connectionAt(1_000, 1_000) == DeviceReportState.Connection.STALE, "Core stale");
        check(state.acceptSnapshot(id, 1, 3, DeviceReportState.Connection.DISCONNECTED,
                1_000, readings), "Explicit disconnect at same sequence");
        check(state.connectionAt(1_000, 1_000) == DeviceReportState.Connection.DISCONNECTED,
                "Disconnect overrides heartbeat");
        check(state.readingAt("battery", 1_000, 1_000).status == DeviceReportState.ReadingStatus.STALE,
                "Disconnected reading is historical");
        check(!state.accept(1, 4, 1_100, readings), "Closed generation cannot revive");
        check(state.acceptSnapshot(id, 2, 0, DeviceReportState.Connection.CONNECTING,
                -1, readings), "Reconnect before heartbeat");
        check(state.connectionAt(1_200, 1_000) == DeviceReportState.Connection.CONNECTING,
                "Reconnect waits for receipt");
        check(state.acceptSnapshot(id, 2, 0, DeviceReportState.Connection.DISCONNECTED,
                -1, readings), "Disconnect during reconnect has no receipt");
        check(!state.accept(1, 5, 1_200, readings), "Delayed old connection");
        check(!state.accept(2, 1, 1_200, readings), "Closed reconnect cannot revive");
        check(state.accept(3, 1, 2_001, readings), "New heartbeat");
        check(state.connectionAt(2_001, 1_000) == DeviceReportState.Connection.ONLINE, "Heartbeat online");
        DeviceReportState.ReadingView old = state.readingAt("battery", 2_001, 1_000);
        check(old.sampledAtMs == 1_000 && old.status == DeviceReportState.ReadingStatus.STALE,
                "Heartbeat cannot refresh old samples");
        check(state.accept(3, 2, 2_100, Map.of("blank", new DeviceReportState.Reading(null, 2_000),
                "unknown", new DeviceReportState.Reading("unavailable", -1))), "Missing readings");
        for (String label : new String[] {"battery", "blank", "unknown"}) {
            check(state.readingAt(label, 2_100, 1_000).status == DeviceReportState.ReadingStatus.MISSING,
                    "Missing or no longer visible field");
        }
        check(state.acceptSnapshot(id, 4, 0, DeviceReportState.Connection.DISCONNECTED,
                -1, Collections.emptyMap()), "Disconnected before first report");
        check(!state.accept(5, 1, 2_200, Map.of("battery", new DeviceReportState.Reading("99", 999))),
                "Missing field cannot reset sample order");
        check(state.accept(5, 1, 2_200, readings), "Reauthenticated");
        check(state.acceptSnapshot(id, 5, 1, DeviceReportState.Connection.REVOKED, -1, null),
                "Revocation takes priority over counters and readings");
        state.revoke();
        check(state.snapshot().isEmpty() && state.generation() == -1 && state.sequence() == -1,
                "Revocation clears cached details");
        check(!state.accept(6, 1, 2_300, readings), "Late report after revocation");
        check(state.connectionAt(2_300, 1_000) == DeviceReportState.Connection.REVOKED, "Revoked state");
    }

    private void checkDeviceFrames() {
        final String secret = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_-abcde";
        DeviceReportClient client = new DeviceReportClient(
                "device-emulator01", "11111111-1111-4111-8111-111111111111", 2, secret);
        try {
            JSONObject connect = new JSONObject(client.connectFrame());
            check(connect.length() == 5, "Connect fields");
            check("device-emulator01".equals(connect.getString("device_id")), "Connect device");
            check(connect.getLong("generation") == 2, "Connect generation");
            check(connect.getString("nonce").length() >= 16, "Connect nonce");
            check(connect.getString("signature").matches("[0-9a-f]{64}"), "Connect signature");

            JSONObject heartbeat = new JSONObject(client.heartbeatFrame());
            check("heartbeat".equals(heartbeat.getString("kind")), "Heartbeat kind");
            check(heartbeat.getLong("seq") == 1, "Heartbeat sequence");

            Map<String, DeviceReportClient.Reading> metrics = new LinkedHashMap<>();
            metrics.put("battery", new DeviceReportClient.Reading("0", 1_000));
            metrics.put("charging", new DeviceReportClient.Reading("false", 1_000));
            JSONObject report = new JSONObject(client.reportFrame(metrics));
            check("report".equals(report.getString("kind")), "Report kind");
            check(report.getLong("seq") == 2, "Report sequence");
            JSONObject battery = report.getJSONObject("metrics").getJSONObject("battery");
            check(Integer.valueOf(0).equals(battery.get("value")), "Numeric zero metric");
            check(Boolean.FALSE.equals(report.getJSONObject("metrics").getJSONObject("charging")
                    .get("value")), "Boolean charging metric");
            check("1970-01-01T00:00:01Z".equals(battery.getString("sampled_at")),
                    "UTC sampled time");
            check(client.sequence() == 2, "Sequence accessor");
        } catch (JSONException error) {
            throw new AssertionError("Invalid generated device frame", error);
        }
    }

    private void checkDeviceFrameRejections() {
        final String secret = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ_-abcde";
        expectIllegalArgument(() -> new DeviceReportClient(
                "not-a-device", "11111111-1111-4111-8111-111111111111", 1, secret),
                "Invalid device id");
        expectIllegalArgument(() -> new DeviceReportClient(
                "device-emulator01", "00000000-0000-0000-0000-000000000000", 1, secret),
                "Zero binding");
        expectIllegalArgument(() -> new DeviceReportClient(
                "device-emulator01", "11111111-1111-4111-8111-111111111111", 0, secret),
                "Invalid generation");
        expectIllegalArgument(() -> new DeviceReportClient(
                "device-emulator01", "11111111-1111-4111-8111-111111111111", 1, "short"),
                "Invalid secret");
        DeviceReportClient client = new DeviceReportClient(
                "device-emulator01", "11111111-1111-4111-8111-111111111111", 1, secret);
        expectIllegalArgument(() -> client.reportFrame(null), "Missing metrics");
    }

    private void expectIllegalArgument(Runnable action, String reason) {
        try {
            action.run();
            throw new AssertionError(reason);
        } catch (IllegalArgumentException expected) {
            // Expected rejection.
        }
    }

    private String text(View view) {
        check(!view.isClickable(), "Unexpected action");
        if (view instanceof TextView value) return value.getText().toString();
        StringBuilder contents = new StringBuilder();
        if (view instanceof ViewGroup group) {
            for (int i = 0; i < group.getChildCount(); i++) contents.append(text(group.getChildAt(i)));
        }
        return contents.toString();
    }

    private void contains(String text, String... values) {
        for (String value : values) check(text.contains(value), "Missing: " + value);
    }

    private void check(boolean passed, String reason) {
        if (!passed) throw new AssertionError(reason);
    }
}

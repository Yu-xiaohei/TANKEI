package com.yunobase.tankei.console;

import android.app.Activity;
import android.app.Instrumentation;
import android.content.Intent;
import android.os.Bundle;
import android.view.View;
import android.view.ViewGroup;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.util.HashMap;
import java.util.Map;
import java.util.Collections;
import java.util.LinkedHashMap;

// Platform-only runner: exercise the installed Activity and actual native text nodes.
public final class test_device_summary extends Instrumentation {
    @Override public void onCreate(Bundle args) {
        super.onCreate(args);
        start();
    }

    @Override public void onStart() {
        Bundle results = new Bundle();
        checkReportState();
        checkDeviceFrames();
        checkDeviceFrameRejections();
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
                results.putString("stream",
                        "PASS: 9 native scenarios + strict device frames, late responses, missing fields, access and report boundaries\n");
            } catch (Throwable error) {
                results.putString("error", android.util.Log.getStackTraceString(error));
            } finally {
                activity.finish();
            }
        });
        finish(results.containsKey("error") ? Activity.RESULT_CANCELED : Activity.RESULT_OK, results);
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
        check(state.accept(2, 0, 2_100, Collections.emptyMap()), "New generation");
        check(state.connectionAt(2_100, 0) == DeviceReportState.Connection.ONLINE, "New generation online");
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
            JSONObject report = new JSONObject(client.reportFrame(metrics));
            check("report".equals(report.getString("kind")), "Report kind");
            check(report.getLong("seq") == 2, "Report sequence");
            JSONObject battery = report.getJSONObject("metrics").getJSONObject("battery");
            check("0".equals(battery.getString("value")), "Zero metric");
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

package com.yunobase.tankei.controlled;

import android.app.Activity;
import android.app.Application;
import android.app.Instrumentation;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Base64;
import android.view.TextureView;
import android.view.View;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.EditText;
import android.widget.TextView;

import java.io.File;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.function.BooleanSupplier;

/** Independent processes for synthetic invitation, owner approval and stop receipt. */
public final class test_device_https extends Instrumentation {
    private static final String ALIAS = "test_tankei_lab_pair";
    private static final int B64 = Base64.URL_SAFE | Base64.NO_WRAP | Base64.NO_PADDING;
    private Bundle arguments;
    private String stage = "setup";
    private TestApp app;

    public static final class TestApp extends LabApplication {
        volatile Connection fixture;
        boolean cameraOnly;

        @Override LocalStop createStop(File directory) {
            return new LocalStop(new File(directory, cameraOnly ? "test_camera_stopped" : "test_lab_stopped"),
                    () -> true);
        }

        @Override Connection connection() { return fixture; }
    }

    @Override public Application newApplication(ClassLoader loader, String name, Context context)
            throws ClassNotFoundException, InstantiationException, IllegalAccessException {
        if (!name.equals(LabApplication.class.getName())) return super.newApplication(loader, name, context);
        app = (TestApp) newApplication(TestApp.class, context);
        return app;
    }

    @Override public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        this.arguments = arguments;
        app.cameraOnly = "camera".equals(arguments.getString("phase"));
        start();
    }

    private static void check(boolean condition) {
        if (!condition) throw new AssertionError();
    }

    @Override public void onStart() {
        Bundle result = new Bundle();
        try {
            // Instrumentation.start() can run before Application.onCreate installs the stop latch.
            waitForIdleSync();
            check(getTargetContext().getPackageName().equals("com.yunobase.tankei.controlled.alpha.lab"));
            check(Build.HARDWARE.startsWith("ranchu") || Build.HARDWARE.startsWith("goldfish"));
            if ("form".equals(arguments.getString("phase"))) {
                checkForm();
                result.putString("stream", "PASS: isolated pairing form\n");
                finish(Activity.RESULT_OK, result);
                return;
            }
            if ("deny".equals(arguments.getString("phase"))) {
                checkDenial();
                result.putString("stream", "PASS: denied camera returns to manual entry\n");
                finish(Activity.RESULT_OK, result);
                return;
            }
            if (app.cameraOnly) {
                checkCamera();
                result.putString("stream", "PASS: camera preview, cancellation, pause and local emergency stop\n");
                finish(Activity.RESULT_OK, result);
                return;
            }
            File root = getTargetContext().getNoBackupFilesDir();
            File path = new File(root, "test_lab_record");
            File marker = new File(root, "test_lab_stopped");
            LocalStop stop = ControlledApplication.localStop();
            var endpoint = new test_device_https_endpoint(Integer.parseInt(arguments.getString("port")),
                    arguments.getString("certificate"));
            DeviceBinding slot = new DeviceBinding(path, ALIAS, stop, endpoint);
            app.fixture = new LabApplication.Connection(slot, endpoint);
            switch (arguments.getString("phase")) {
                case "claim" -> {
                    stage = "invite";
                    check(!path.exists() && !marker.exists());
                    byte[] random = new byte[32];
                    new SecureRandom().nextBytes(random);
                    String proof = Base64.encodeToString(random, B64);
                    Bundle ready = new Bundle();
                    ready.putString("image_check", digest(proof));
                    sendStatus(1, ready);
                    byte[] image = endpoint.readImage(proof);
                    stage = "decode";
                    String code = decode(image);
                    stage = "claim";
                    endpoint.dropClaimReply = true;
                    Activity form = launch();
                    EditText field = form.findViewById(R.id.invitation);
                    TextView next = form.findViewById(R.id.pairing_action);
                    await(() -> field.isShown() && field.isEnabled());
                    runOnMainSync(() -> field.setText("https://example.invalid/"));
                    await(() -> !next.isEnabled());
                    runOnMainSync(() -> field.setText(code.replace("-", "")));
                    await(next::isEnabled);
                    runOnMainSync(() -> {
                        next.performClick();
                        next.performClick();
                    });
                    await(() -> next.isEnabled() && form.getString(R.string.pair_review).contentEquals(next.getText()));
                    check(!endpoint.dropClaimReply);
                    stage = "recover";
                    runOnMainSync(form::finish);
                    Activity recovered = launch();
                    click(recovered, R.string.pair_review);
                    TextView print = recovered.findViewById(R.id.fingerprint);
                    await(() -> print.isShown() && print.getText().length() > 0);
                    String[] observed = new String[1];
                    runOnMainSync(() -> observed[0] = print.getText().toString().replaceAll("\\s", ""));
                    check(observed[0].matches("[a-f0-9]{64}"));
                    check(slot.bind() == DeviceBinding.Phase.PENDING);
                    result.putString("match", digest(observed[0]));
                    runOnMainSync(recovered::finish);
                }
                case "bind" -> {
                    stage = "approval";
                    Activity screen = launch();
                    click(screen, R.string.pair_review);
                    stage = "bind";
                    endpoint.dropBindReply = true;
                    click(screen, R.string.pair_bind);
                    awaitLabel(screen, R.id.stop_status, R.string.pair_unknown);
                    check(!endpoint.dropBindReply && slot.localRecord() == DeviceBinding.LocalRecord.BIND_ATTEMPT);
                    stage = "reconcile";
                    click(screen, R.string.pair_review);
                    click(screen, R.string.pair_check_stop);
                    awaitLabel(screen, R.id.binding_state, R.string.pair_bound);
                    runOnMainSync(screen::finish);
                }
                case "stop" -> {
                    stage = "stop";
                    endpoint.dropStopReply = true;
                    Activity screen = launch();
                    click(screen, R.string.pair_check_stop);
                    awaitLabel(screen, R.id.stop_receipt, R.string.receipt_unconfirmed);
                    check(!endpoint.dropStopReply && stop.state() == LocalStop.State.STOPPED);
                    stage = "receipt";
                    click(screen, R.string.pair_check_receipt);
                    awaitLabel(screen, R.id.stop_receipt, R.string.pair_receipt_confirmed);
                    await(() -> !screen.findViewById(R.id.stop_action).isEnabled());
                    runOnMainSync(screen::finish);
                }
                case "revoked" -> {
                    stage = "revoked";
                    check(stop.state() == LocalStop.State.STOPPED);
                    check(slot.syncStop(endpoint) == DeviceBinding.StopResult.UNCONFIRMED);
                    try {
                        slot.reconnect();
                        throw new AssertionError();
                    } catch (IllegalStateException expected) {
                        check(stop.state() == LocalStop.State.STOPPED);
                    }
                }
                case "discard" -> {
                    stage = "discard";
                    slot.discard();
                    Files.deleteIfExists(marker.toPath());
                    KeyStore keys = KeyStore.getInstance("AndroidKeyStore");
                    keys.load(null);
                    check(!path.exists() && !keys.containsAlias(ALIAS) && !marker.exists());
                }
                default -> throw new IllegalArgumentException();
            }
            result.putString("stream", "PASS: local HTTPS " + stage + "\n");
            finish(Activity.RESULT_OK, result);
        } catch (Throwable failure) {
            result.putString("error", stage + ": " + failure.getClass().getSimpleName());
            finish(Activity.RESULT_CANCELED, result);
        }
    }

    private Activity launch() {
        Intent intent = getTargetContext().getPackageManager()
                .getLaunchIntentForPackage(getTargetContext().getPackageName());
        check(intent != null);
        return startActivitySync(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TASK));
    }

    private void await(BooleanSupplier condition) {
        long deadline = SystemClock.elapsedRealtime() + 12_000;
        boolean[] ready = new boolean[1];
        while (SystemClock.elapsedRealtime() < deadline) {
            runOnMainSync(() -> ready[0] = condition.getAsBoolean());
            if (ready[0]) return;
            SystemClock.sleep(35);
        }
        throw new AssertionError();
    }

    private void awaitLabel(Activity screen, int id, int text) {
        TextView label = screen.findViewById(id);
        await(() -> screen.getString(text).contentEquals(label.getText()));
    }

    private void click(Activity screen, int text) {
        TextView action = screen.findViewById(R.id.pairing_action);
        await(() -> action.isEnabled() && action.isShown() && screen.getString(text).contentEquals(action.getText()));
        runOnMainSync(action::performClick);
    }

    private void checkDenial() {
        stage = "dialog";
        check(getTargetContext().checkSelfPermission(android.Manifest.permission.CAMERA)
                == android.content.pm.PackageManager.PERMISSION_DENIED);
        var automation = getUiAutomation();
        Activity screen = launch();
        try {
            runOnMainSync(() -> screen.findViewById(R.id.pair_scan).performClick());
            long deadline = SystemClock.elapsedRealtime() + 10_000;
            boolean denied = false;
            while (!denied && SystemClock.elapsedRealtime() < deadline) {
                AccessibilityNodeInfo root = automation.getRootInActiveWindow();
                if (root != null) {
                    var buttons = root.findAccessibilityNodeInfosByViewId(
                            "com.android.permissioncontroller:id/permission_deny_button");
                    if (buttons.size() == 1) denied = buttons.get(0).performAction(AccessibilityNodeInfo.ACTION_CLICK);
                }
                if (!denied) SystemClock.sleep(75);
            }
            check(denied);
            stage = "denial";
            awaitLabel(screen, R.id.pair_note, R.string.pair_camera_failed);
            await(() -> screen.findViewById(R.id.pair_note).isShown() &&
                    screen.findViewById(R.id.invitation).isEnabled() && !screen.findViewById(R.id.pair_preview).isShown());
        } finally {
            runOnMainSync(screen::finish);
        }
    }

    private void checkCamera() throws IOException {
        stage = "camera";
        File marker = new File(getTargetContext().getNoBackupFilesDir(), "test_camera_stopped");
        check(Files.notExists(marker.toPath()));
        Activity screen = launch();
        try {
            TextureView preview = screen.findViewById(R.id.pair_preview);
            View scan = screen.findViewById(R.id.pair_scan);
            await(() -> !preview.isShown() && scan.isEnabled());
            runOnMainSync(scan::performClick);
            await(() -> preview.isAvailable() && preview.isShown() && preview.getSurfaceTexture() != null
                    && preview.getSurfaceTexture().getTimestamp() > 0);
            stage = "cancel";
            runOnMainSync(scan::performClick);
            await(() -> !preview.isShown() && screen.findViewById(R.id.invitation).isShown());
            runOnMainSync(scan::performClick);
            await(() -> preview.isShown() && preview.isAvailable());
            stage = "pause";
            runOnMainSync(() -> {
                callActivityOnPause(screen);
                callActivityOnResume(screen);
            });
            await(() -> !preview.isShown() && scan.isEnabled());
            stage = "emergency";
            runOnMainSync(scan::performClick);
            await(() -> preview.isShown() && preview.isAvailable());
            runOnMainSync(() -> screen.findViewById(R.id.stop_action).performClick());
            await(() -> !preview.isShown() && !scan.isShown() && !screen.findViewById(R.id.stop_action).isEnabled());
            check(marker.isFile());
        } finally {
            runOnMainSync(screen::finish);
            Files.deleteIfExists(marker.toPath());
        }
    }

    private void checkForm() {
        Activity activity = launch();
        waitForIdleSync();
        Throwable[] failure = new Throwable[1];
        runOnMainSync(() -> {
            try {
                stage = "form";
                View root = activity.findViewById(android.R.id.content);
                EditText field = root.findViewWithTag("invitation");
                TextView action = root.findViewWithTag("pairing_action");
                check(field != null && action != null && !action.isEnabled());
                check((activity.getWindow().getAttributes().flags & WindowManager.LayoutParams.FLAG_SECURE) != 0);
                check(field.getLabelFor() == View.NO_ID && root.findViewById(R.id.pair_label).getLabelFor() == field.getId());
                stage = "layout";
                for (int id : new int[]{R.id.node_brand, R.id.stop_status, R.id.stop_detail, R.id.pair_label,
                        R.id.pair_scan, R.id.pairing_action, R.id.stop_action}) {
                    TextView text = root.findViewById(id);
                    var layout = text.getLayout();
                    check(layout != null && layout.getLineCount() > 0);
                    check(layout.getLineEnd(layout.getLineCount() - 1) == text.length());
                    for (int line = 0; line < layout.getLineCount(); line++) {
                        check(layout.getEllipsisCount(line) == 0);
                        check(layout.getLineMax(line) <= layout.getWidth() + 1);
                    }
                }
                stage = "input";
                check(!field.isSaveEnabled() && !field.isLongClickable());
                check(root.findViewById(R.id.stop_action).isEnabled());
                field.setText("https://example.invalid/");
                TextView note = root.findViewById(R.id.pair_note);
                check(!action.isEnabled() && activity.getString(R.string.pair_invalid).contentEquals(note.getText()));
                field.setText("ABCD".repeat(8));
                check(note.isShown() && activity.getString(R.string.pair_valid).contentEquals(note.getText()));
                check(!action.isEnabled()); // No endpoint in the unconfigured Lab app.
                stage = "privacy";
                callActivityOnPause(activity);
                check(field.length() == 0);
                callActivityOnResume(activity);
            } catch (Throwable error) {
                failure[0] = error;
            } finally {
                activity.finish();
            }
        });
        if (failure[0] != null) throw new AssertionError();
    }

    private static String digest(String value) throws Exception {
        byte[] hash = MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.US_ASCII));
        return Base64.encodeToString(hash, B64);
    }

    private static String decode(byte[] png) {
        BitmapFactory.Options bounds = new BitmapFactory.Options();
        bounds.inJustDecodeBounds = true;
        BitmapFactory.decodeByteArray(png, 0, png.length, bounds);
        check("image/png".equals(bounds.outMimeType) && bounds.outWidth == bounds.outHeight
                && bounds.outWidth >= 32 && bounds.outWidth <= 2048);
        Bitmap bitmap = BitmapFactory.decodeByteArray(png, 0, png.length);
        check(bitmap != null);
        try {
            int size = bitmap.getWidth();
            int[] pixels = new int[size * size];
            bitmap.getPixels(pixels, 0, size, 0, 0, size, size);
            String decoded = PairingCode.fromPixels(pixels, size, size);
            // Android's luma plane may have row padding but no padding after the last pixel.
            int stride = size + 19;
            ByteBuffer plane = ByteBuffer.allocate(stride * (size - 1) + size);
            for (int row = 0; row < size; row++) {
                for (int column = 0; column < size; column++) {
                    plane.put(row * stride + column, (byte) pixels[row * size + column]);
                }
            }
            check(decoded.equals(PairingCamera.decode(plane.asReadOnlyBuffer(), size, size, stride)));
            plane.limit(plane.limit() - 1);
            check(PairingCamera.decode(plane, size, size, stride) == null);
            check(PairingCamera.decode(plane, size, size, Integer.MAX_VALUE) == null);
            return decoded;
        } finally {
            bitmap.recycle();
        }
    }
}

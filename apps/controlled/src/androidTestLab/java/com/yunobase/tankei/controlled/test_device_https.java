package com.yunobase.tankei.controlled;

import android.app.Activity;
import android.app.Instrumentation;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Build;
import android.os.Bundle;
import android.util.Base64;

import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.SecureRandom;

/** Independent processes for synthetic invitation, owner approval and stop receipt. */
public final class test_device_https extends Instrumentation {
    private static final String ALIAS = "test_tankei_lab_pair";
    private static final int B64 = Base64.URL_SAFE | Base64.NO_WRAP | Base64.NO_PADDING;
    private Bundle arguments;
    private String stage = "setup";

    @Override public void onCreate(Bundle arguments) {
        super.onCreate(arguments);
        this.arguments = arguments;
        start();
    }

    private static void check(boolean condition) {
        if (!condition) throw new AssertionError();
    }

    @Override public void onStart() {
        Bundle result = new Bundle();
        try {
            check(getTargetContext().getPackageName().equals("com.yunobase.tankei.controlled.alpha.lab"));
            check(Build.HARDWARE.startsWith("ranchu") || Build.HARDWARE.startsWith("goldfish"));
            File root = getTargetContext().getNoBackupFilesDir();
            File path = new File(root, "test_lab_record");
            File marker = new File(root, "test_lab_stopped");
            LocalStop stop = new LocalStop(marker, () -> true);
            var endpoint = new test_device_https_endpoint(Integer.parseInt(arguments.getString("port")),
                    arguments.getString("certificate"));
            DeviceBinding slot = new DeviceBinding(path, ALIAS, stop, endpoint);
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
                    try {
                        slot.claim(code);
                        throw new AssertionError();
                    } catch (IOException expected) {
                        check(!endpoint.dropClaimReply);
                    }
                    stage = "recover";
                    var reopened = new DeviceBinding(path, ALIAS, stop, endpoint);
                    DeviceBinding.Review review = reopened.review();
                    check(review.phase() == DeviceBinding.Phase.PENDING);
                    check(reopened.bind() == DeviceBinding.Phase.PENDING);
                    result.putString("match", digest(review.fingerprint()));
                }
                case "bind" -> {
                    stage = "approval";
                    check(slot.review().phase() == DeviceBinding.Phase.CONFIRMED);
                    stage = "bind";
                    check(slot.bind() == DeviceBinding.Phase.BOUND);
                    check(slot.review().phase() == DeviceBinding.Phase.BOUND);
                    check(slot.syncStop(endpoint) == DeviceBinding.StopResult.ACTIVE);
                }
                case "stop" -> {
                    stage = "stop";
                    endpoint.dropStopReply = true;
                    check(slot.syncStop(endpoint) == DeviceBinding.StopResult.UNCONFIRMED);
                    check(!endpoint.dropStopReply && stop.state() == LocalStop.State.STOPPED);
                    stage = "receipt";
                    check(slot.syncStop(endpoint) == DeviceBinding.StopResult.CONFIRMED);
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
            return PairingCode.fromPixels(pixels, size, size);
        } finally {
            bitmap.recycle();
        }
    }
}

package com.yunobase.tankei.controlled;

import android.Manifest;
import android.content.Context;
import android.content.pm.PackageManager;
import android.graphics.ImageFormat;
import android.graphics.Matrix;
import android.graphics.SurfaceTexture;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.params.OutputConfiguration;
import android.hardware.camera2.params.SessionConfiguration;
import android.media.Image;
import android.media.ImageReader;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.SystemClock;
import android.util.Size;
import android.view.Surface;
import android.view.TextureView;

import com.google.zxing.PlanarYUVLuminanceSource;

import java.nio.ByteBuffer;
import java.util.Arrays;
import java.util.List;
import java.util.function.Consumer;

/** One foreground scan. Keep the preview on the UI thread and decode only the luma plane. */
final class PairingCamera implements TextureView.SurfaceTextureListener {
    private final TextureView view;
    private final Consumer<String> result;
    private final HandlerThread decoder = new HandlerThread("pair-qr");
    private final Runnable timeout = () -> finish(null);
    private CameraDevice device;
    private CameraCaptureSession session;
    private ImageReader reader;
    private Surface surface;
    private Size size;
    private int sensor;
    private long last;
    private volatile boolean closed;

    PairingCamera(TextureView view, Consumer<String> result) {
        this.view = view;
        this.result = result;
    }

    void start() {
        view.setSurfaceTextureListener(this);
        view.postDelayed(timeout, 30_000);
        if (view.isAvailable()) onSurfaceTextureAvailable(view.getSurfaceTexture(), view.getWidth(), view.getHeight());
    }

    void close() {
        if (closed) return;
        closed = true;
        view.setSurfaceTextureListener(null);
        view.removeCallbacks(timeout);
        if (session != null) session.close();
        if (device != null) device.close();
        if (surface != null) surface.release();
        if (reader != null) {
            reader.setOnImageAvailableListener(null, null);
            new Handler(decoder.getLooper()).post(reader::close);
        }
        if (decoder.isAlive()) decoder.quitSafely();
    }

    private void finish(String value) {
        if (!closed) {
            close();
            result.accept(value);
        }
    }

    @Override public void onSurfaceTextureAvailable(SurfaceTexture texture, int width, int height) {
        if (closed || surface != null) return;
        Context context = view.getContext();
        CameraManager manager = context.getSystemService(CameraManager.class);
        try {
            if (manager == null || context.checkSelfPermission(Manifest.permission.CAMERA)
                    != PackageManager.PERMISSION_GRANTED) {
                finish(null);
                return;
            }
            for (String id : manager.getCameraIdList()) {
                CameraCharacteristics info = manager.getCameraCharacteristics(id);
                if (!Integer.valueOf(CameraCharacteristics.LENS_FACING_BACK)
                        .equals(info.get(CameraCharacteristics.LENS_FACING))) continue;
                var streams = info.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
                if (streams == null) continue;
                Size[] images = streams.getOutputSizes(ImageFormat.YUV_420_888);
                Size[] previews = streams.getOutputSizes(SurfaceTexture.class);
                if (images == null || previews == null) continue;
                for (Size option : images) {
                    if (option.getWidth() <= 1280 && option.getHeight() <= 960
                            && (size == null || size.getWidth() < option.getWidth())
                            && Arrays.asList(previews).contains(option)) size = option;
                }
                if (size == null) continue;
                sensor = info.get(CameraCharacteristics.SENSOR_ORIENTATION);
                texture.setDefaultBufferSize(size.getWidth(), size.getHeight());
                onSurfaceTextureSizeChanged(texture, width, height);
                surface = new Surface(texture);
                decoder.start();
                reader = ImageReader.newInstance(size.getWidth(), size.getHeight(), ImageFormat.YUV_420_888, 2);
                reader.setOnImageAvailableListener(this::read, new Handler(decoder.getLooper()));
                manager.openCamera(id, context.getMainExecutor(), camera);
                return;
            }
        } catch (CameraAccessException | RuntimeException unavailable) {
            // Fall back to the manual entry, without logging frame data or camera identifiers.
        }
        finish(null);
    }

    private final CameraDevice.StateCallback camera = new CameraDevice.StateCallback() {
        @Override public void onOpened(CameraDevice opened) {
            if (closed) { opened.close(); return; }
            device = opened;
            try {
                device.createCaptureSession(new SessionConfiguration(SessionConfiguration.SESSION_REGULAR,
                        List.of(new OutputConfiguration(surface), new OutputConfiguration(reader.getSurface())),
                        view.getContext().getMainExecutor(), capture));
            } catch (CameraAccessException | RuntimeException failure) {
                finish(null);
            }
        }
        @Override public void onDisconnected(CameraDevice opened) { opened.close(); finish(null); }
        @Override public void onError(CameraDevice opened, int error) { opened.close(); finish(null); }
    };

    private final CameraCaptureSession.StateCallback capture = new CameraCaptureSession.StateCallback() {
        @Override public void onConfigured(CameraCaptureSession configured) {
            if (closed) { configured.close(); return; }
            session = configured;
            try {
                var request = device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
                request.addTarget(surface);
                request.addTarget(reader.getSurface());
                session.setRepeatingRequest(request.build(), null, null);
            } catch (CameraAccessException | RuntimeException failure) {
                finish(null);
            }
        }
        @Override public void onConfigureFailed(CameraCaptureSession failed) { failed.close(); finish(null); }
    };

    private void read(ImageReader source) {
        if (closed) return;
        try (Image image = source.acquireLatestImage()) {
            long now = SystemClock.elapsedRealtime();
            if (image == null || now - last < 200) return;
            last = now;
            Image.Plane y = image.getPlanes()[0];
            if (y.getPixelStride() != 1) return;
            String value = decode(y.getBuffer(), image.getWidth(), image.getHeight(), y.getRowStride());
            if (value != null && !closed) view.post(() -> finish(value));
        } catch (RuntimeException failure) {
            if (!closed) view.post(() -> finish(null));
        }
    }

    static String decode(ByteBuffer plane, int width, int height, int stride) {
        if (width < 32 || height < 32 || width > 2048 || height > 2048 || stride < width
                || (long) stride * (height - 1) + width > plane.remaining()) return null;
        byte[] luma = new byte[width * height];
        ByteBuffer input = plane.slice();
        try {
            for (int i = 0; i < height; i++) {
                input.position(i * stride);
                input.get(luma, i * width, width);
            }
            return PairingCode.decode(new PlanarYUVLuminanceSource(luma, width, height, 0, 0, width, height, false));
        } catch (IllegalArgumentException unreadable) {
            return null;
        } finally {
            Arrays.fill(luma, (byte) 0);
        }
    }

    @Override public void onSurfaceTextureSizeChanged(SurfaceTexture texture, int width, int height) {
        if (size == null || width == 0 || height == 0) return;
        int rotation = view.getDisplay().getRotation() * 90;
        boolean swap = (sensor - rotation) % 180 != 0;
        float w = swap ? size.getHeight() : size.getWidth();
        float h = swap ? size.getWidth() : size.getHeight();
        float scale = Math.max(width / w, height / h);
        Matrix transform = new Matrix();
        transform.setRotate(-rotation, width / 2f, height / 2f);
        transform.postScale(scale * w / (rotation % 180 == 0 ? width : height),
                scale * h / (rotation % 180 == 0 ? height : width), width / 2f, height / 2f);
        view.setTransform(transform);
    }

    @Override public void onSurfaceTextureUpdated(SurfaceTexture texture) {}
    @Override public boolean onSurfaceTextureDestroyed(SurfaceTexture texture) {
        finish(null);
        return true;
    }
}

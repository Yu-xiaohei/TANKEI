package com.yunobase.tankei.controlled;

import android.Manifest;
import android.content.pm.PackageManager;
import android.text.Editable;
import android.text.InputFilter;
import android.text.TextWatcher;
import android.view.TextureView;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;

import java.io.IOException;
import java.util.Locale;
import java.util.concurrent.Executor;

final class PairingPanel implements LocalStopActivity.Panel {
    private enum Page { INPUT, LOOKUP, PENDING, APPROVED, BOUND, STOP_CHECK, RECEIPT, PAUSED, BLOCKED }
    private enum Permission { IDLE, REQUESTED, ALLOWED, DENIED }
    private record Result(Page page, String fingerprint) {
        Result(Page page) { this(page, null); }
        @Override public String toString() { return page.name(); }
    }
    private interface Operation { Result run() throws IOException; }

    private final LocalStopActivity screen;
    private final LabApplication.Connection connection;
    private final Executor worker;
    private final LocalStop stop = ControlledApplication.localStop();
    private final TextView title, detail, label, print, note, binding;
    private final EditText code;
    private final Button action, scan;
    private final TextureView preview;
    private static final int CAMERA_REQUEST = 110;
    private PairingCamera camera;
    private boolean active, busy;
    private Permission permission = Permission.IDLE;
    private long revision;
    private Page page;

    PairingPanel(LocalStopActivity screen, LabApplication.Connection connection, Executor worker) {
        this.screen = screen;
        this.connection = connection;
        this.worker = worker;
        screen.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        screen.getLayoutInflater().inflate(R.layout.pairing, screen.findViewById(R.id.enrollment));
        ((TextView) screen.findViewById(R.id.node_brand)).setText(R.string.lab_name);
        title = screen.findViewById(R.id.stop_status);
        detail = screen.findViewById(R.id.stop_detail);
        label = screen.findViewById(R.id.pair_label);
        print = screen.findViewById(R.id.fingerprint);
        note = screen.findViewById(R.id.pair_note);
        binding = screen.findViewById(R.id.binding_state);
        action = screen.findViewById(R.id.pairing_action);
        scan = screen.findViewById(R.id.pair_scan);
        preview = screen.findViewById(R.id.pair_preview);
        code = screen.findViewById(R.id.invitation);
        code.setFilters(new InputFilter[]{new InputFilter.LengthFilter(40)});
        code.setLongClickable(false);
        code.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) {}
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) {}
            @Override public void afterTextChanged(Editable s) { validate(); }
        });
        action.setOnClickListener(view -> submit());
        scan.setOnClickListener(view -> toggleScan());
    }

    @Override public void resume() {
        active = true;
        if (connection == null) render(new Result(Page.INPUT));
        else {
            screen.findViewById(R.id.enrollment).setVisibility(View.GONE);
            binding.setText(R.string.pair_unverified);
            request(this::local, Page.BLOCKED);
        }
    }

    @Override public void pause() {
        active = false;
        revision++;
        if (permission != Permission.REQUESTED) permission = Permission.IDLE;
        closeCamera();
        code.setText("");
        print.setText("");
        enable(false);
    }

    @Override public void stopped() {
        permission = Permission.IDLE;
        closeCamera();
        code.setText("");
        print.setText("");
        hideKeyboard();
        resume();
    }

    private Result local() throws IOException {
        return new Result(switch (connection.slot().localRecord()) {
            case EMPTY -> Page.INPUT;
            case CLAIM -> Page.LOOKUP;
            case BIND_ATTEMPT -> Page.STOP_CHECK;
        });
    }

    private void request(Operation operation, Page failure) {
        long ticket = ++revision;
        busy = true;
        enable(false);
        print.setText("");
        action.setText(R.string.pair_busy);
        worker.execute(() -> {
            try {
                Result result = operation.run();
                screen.runOnUiThread(() -> {
                    if (active && ticket == revision) render(result);
                });
            } catch (IOException | RuntimeException unavailable) {
                screen.runOnUiThread(() -> {
                    if (active && ticket == revision) {
                        render(new Result(failure));
                        if (stop.state() == LocalStop.State.NOT_REQUESTED) message(R.string.pair_error);
                    }
                });
            }
        });
    }

    private void submit() {
        if (!active || busy || !action.isEnabled() || connection == null) return;
        DeviceBinding slot = connection.slot();
        switch (page) {
            case INPUT -> {
                String normalized = manual();
                if (normalized == null) return;
                code.setText("");
                hideKeyboard();
                request(() -> new Result(Page.PENDING, slot.claim(normalized)), Page.LOOKUP);
            }
            case LOOKUP, PENDING -> request(() -> {
                DeviceBinding.Review review = slot.review();
                return switch (review.phase()) {
                    case PENDING -> new Result(Page.PENDING, review.fingerprint());
                    case CONFIRMED -> new Result(Page.APPROVED);
                    case BOUND -> new Result(Page.STOP_CHECK);
                };
            }, Page.LOOKUP);
            case APPROVED -> request(() -> new Result(slot.bind() == DeviceBinding.Phase.BOUND
                    ? Page.BOUND : Page.LOOKUP), Page.LOOKUP);
            case STOP_CHECK, BOUND, RECEIPT -> request(() -> new Result(switch (slot.syncStop(connection.receipt())) {
                case ACTIVE -> Page.BOUND;
                case CONFIRMED -> Page.PAUSED;
                case UNCONFIRMED -> Page.STOP_CHECK;
            }), Page.STOP_CHECK);
            default -> { }
        }
    }

    private void render(Result result) {
        busy = false;
        screen.refreshStop();
        screen.findViewById(R.id.enrollment).setVisibility(View.VISIBLE);
        page = result.page();
        if (stop.state() != LocalStop.State.NOT_REQUESTED) {
            if (page == Page.STOP_CHECK && stop.state() == LocalStop.State.STOPPED) page = Page.RECEIPT;
            else if (page != Page.PAUSED) page = Page.BLOCKED;
        }
        message(0);
        boolean input = page == Page.INPUT;
        boolean pending = page == Page.PENDING;
        label.setVisibility(input || pending ? View.VISIBLE : View.GONE);
        label.setText(pending ? R.string.pair_fingerprint : R.string.pair_label);
        label.setLabelFor(pending ? R.id.fingerprint : R.id.invitation);
        print.setText(pending ? result.fingerprint().replaceAll("(.{4})(?=.)", "$1 ") : "");
        print.setVisibility(pending ? View.VISIBLE : View.GONE);
        code.setVisibility(input ? View.VISIBLE : View.GONE);
        scan.setVisibility(input ? View.VISIBLE : View.GONE);
        action.setVisibility(page == Page.PAUSED || page == Page.BLOCKED ? View.GONE : View.VISIBLE);
        binding.setText(result.page() == Page.INPUT ? R.string.binding_value : page == Page.BOUND
                ? R.string.pair_bound : R.string.pair_unverified);
        switch (page) {
            case INPUT -> describe(R.string.pair_title, connection == null
                    ? R.string.pair_offline : R.string.pair_detail, R.string.pair_submit);
            case LOOKUP -> describe(R.string.pair_unknown, R.string.pair_unknown_detail, R.string.pair_review);
            case PENDING -> describe(R.string.pair_pending, R.string.pair_pending_detail, R.string.pair_review);
            case APPROVED -> describe(R.string.pair_approved, R.string.pair_approved_detail, R.string.pair_bind);
            case BOUND -> describe(R.string.pair_bound, R.string.pair_bound_detail, R.string.pair_check_stop);
            case STOP_CHECK -> describe(R.string.pair_unverified, R.string.pair_stop_detail, R.string.pair_check_stop);
            case RECEIPT -> action.setText(R.string.pair_check_receipt);
            case PAUSED -> ((TextView) screen.findViewById(R.id.stop_receipt)).setText(R.string.pair_receipt_confirmed);
            case BLOCKED -> {
                if (stop.state() == LocalStop.State.NOT_REQUESTED) {
                    title.setText(R.string.pair_unverified);
                    detail.setText(R.string.pair_error);
                }
            }
        }
        enable(true);
        if (input) validate();
        consumePermission();
    }

    private void describe(int heading, int description, int button) {
        title.setText(heading);
        detail.setText(description);
        action.setText(button);
    }

    private void enable(boolean value) {
        code.setEnabled(value && page == Page.INPUT);
        scan.setEnabled(value && page == Page.INPUT);
        action.setEnabled(value && connection != null && action.getVisibility() == View.VISIBLE);
        action.setAlpha(action.isEnabled() ? 1f : .55f);
    }

    private void message(int text) {
        note.setVisibility(text == 0 ? View.GONE : View.VISIBLE);
        if (text != 0) note.setText(text);
    }

    private String manual() {
        String text = code.getText().toString();
        if (!text.matches("[a-zA-Z2-7-]{32,39}")) return null;
        if (text.length() == 32) text = text.replaceAll("(.{4})(?=.)", "$1-");
        try {
            return PairingCode.manual(text.toUpperCase(Locale.ROOT));
        } catch (IllegalArgumentException invalid) {
            return null;
        }
    }

    private void validate() {
        if (!active || busy || page != Page.INPUT || camera != null) return;
        boolean valid = manual() != null;
        action.setEnabled(valid && connection != null);
        action.setAlpha(action.isEnabled() ? 1f : .55f);
        message(valid ? R.string.pair_valid : code.length() > 0 &&
                (!code.getText().toString().matches("[a-zA-Z2-7-]+") || code.length() >= 39)
                ? R.string.pair_invalid : 0);
    }

    private void hideKeyboard() {
        code.clearFocus();
        if (code.getWindowInsetsController() != null) code.getWindowInsetsController().hide(WindowInsets.Type.ime());
    }

    private boolean granted() {
        return screen.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED;
    }

    private void toggleScan() {
        if (!active || busy || page != Page.INPUT || permission != Permission.IDLE) return;
        if (camera != null) {
            closeCamera();
            validate();
        } else if (!granted()) {
            permission = Permission.REQUESTED;
            screen.requestPermissions(new String[]{Manifest.permission.CAMERA}, CAMERA_REQUEST);
        } else startCamera();
    }

    @Override public void permission(int request, boolean granted) {
        if (request != CAMERA_REQUEST || permission != Permission.REQUESTED) return;
        permission = granted ? Permission.ALLOWED : Permission.DENIED;
        consumePermission();
    }

    // Android can deliver the answer before onResume or before the local slot has loaded.
    private void consumePermission() {
        if (!active || busy || permission == Permission.IDLE || permission == Permission.REQUESTED) return;
        boolean allowed = permission == Permission.ALLOWED;
        permission = Permission.IDLE;
        if (page != Page.INPUT) return;
        if (allowed && granted()) startCamera();
        else message(R.string.pair_camera_failed);
    }

    private void startCamera() {
        hideKeyboard();
        code.setText("");
        label.setVisibility(View.GONE);
        code.setVisibility(View.GONE);
        preview.setVisibility(View.VISIBLE);
        scan.setText(R.string.pair_cancel);
        message(R.string.pair_camera);
        long ticket = ++revision;
        camera = new PairingCamera(preview, value -> {
            if (!active || ticket != revision || camera == null) return;
            closeCamera();
            if (value == null) message(R.string.pair_camera_failed);
            else code.setText(value);
        });
        camera.start();
    }

    private void closeCamera() {
        if (camera == null) return;
        camera.close();
        camera = null;
        preview.setVisibility(View.GONE);
        scan.setText(R.string.pair_scan);
        code.setVisibility(View.VISIBLE);
        label.setVisibility(View.VISIBLE);
    }
}

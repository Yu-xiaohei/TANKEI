package com.yunobase.tankei.controlled;

import android.content.Context;

import com.google.zxing.BarcodeFormat;
import com.google.zxing.common.BitMatrix;
import com.google.zxing.qrcode.QRCodeWriter;

import org.json.JSONObject;

import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.KeyStore;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.UUID;

/** Synthetic Core boundary. The fixture does not contact a network or access the real app vault. */
final class test_device_binding {
    private static final String MANUAL = sampleCode();
    private static final String QR = "TANKEI:1:" + MANUAL.replace("-", "");

    private static String sampleCode() {
        SecureRandom random = new SecureRandom();
        StringBuilder code = new StringBuilder();
        String alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
        for (int i = 0; i < 32; i++) {
            if (i > 0 && i % 4 == 0) code.append('-');
            code.append(alphabet.charAt(random.nextInt(alphabet.length())));
        }
        return code.toString();
    }

    private static final class Endpoint implements DeviceBinding.Endpoint {
        final UUID pair = UUID.randomUUID();
        final UUID binding = UUID.randomUUID();
        String device;
        String secret;
        int claims;
        int calls;
        boolean loseClaim;
        boolean wrongReference;
        boolean pending;
        boolean loseReply;
        boolean cancelled;

        @Override public UUID claim(String code, String device, String secret) throws IOException {
            check(code.equals(MANUAL) && device.matches("device-[a-z0-9]{32}"), "claim fields");
            check(secret.matches("[A-Za-z0-9_-]{43}"), "secret encoding");
            this.device = device;
            this.secret = secret;
            claims++;
            if (loseClaim) throw new IOException("test lost claim");
            return pair;
        }

        @Override public DeviceBinding.Claim status(String device, String secret) {
            check(this.device.equals(device) && this.secret.equals(secret), "claim identity changed");
            if (cancelled) return null;
            return new DeviceBinding.Claim(wrongReference ? UUID.randomUUID() : pair,
                    pending ? DeviceBinding.Phase.PENDING
                            : calls == claims ? DeviceBinding.Phase.BOUND : DeviceBinding.Phase.CONFIRMED);
        }

        @Override public UUID bind(UUID ref, String device, String secret) throws IOException {
            check(pair.equals(ref) && this.device.equals(device) && this.secret.equals(secret), "binding identity");
            calls++;
            if (loseReply) throw new IOException("test lost reply");
            return cancelled ? null : binding;
        }

        @Override public UUID resolve(UUID ref, String device, String secret) {
            check(pair.equals(ref) && this.device.equals(device) && this.secret.equals(secret), "restore identity");
            return calls == 1 && !cancelled ? binding : null;
        }
    }

    static void run(Context context) throws Exception {
        check(MANUAL.equals(PairingCode.manual(MANUAL)), "manual");
        check(MANUAL.equals(decode(QR)), "QR and manual differ");
        for (String invalid : new String[]{"", QR, MANUAL.toLowerCase(java.util.Locale.ROOT),
                " " + MANUAL, MANUAL + "\n", "1" + MANUAL.substring(1)}) {
            rejects(() -> PairingCode.manual(invalid));
        }
        rejects(() -> decode("https://example.invalid/" + QR));
        rejects(() -> decode(QR.replace(":1:", ":2:")));
        rejects(() -> PairingCode.fromPixels(new int[12], 100, 100));
        rejects(() -> PairingCode.fromPixels(new int[12], Integer.MAX_VALUE, 2));
        rejects(() -> PairingCode.fromPixels(new int[128 * 128], 128, 128));
        checkInterruptedClaim(context);
        checkStopReceipt(context);

        File dir = Files.createTempDirectory(context.getNoBackupFilesDir().toPath(), "test_binding_").toFile();
        File state = new File(dir, "record");
        File marker = new File(dir, "stop");
        String alias = "test_tankei_" + UUID.randomUUID();
        LocalStop stop = new LocalStop(marker, () -> true);
        Endpoint core = new Endpoint();
        try {
            DeviceBinding first = new DeviceBinding(state, alias, stop, core);
            check(first.localRecord() == DeviceBinding.LocalRecord.EMPTY, "new device not empty");
            rejects(first::reconnect);
            String fingerprint = first.claim(decode(QR));
            check(first.localRecord() == DeviceBinding.LocalRecord.CLAIM, "pending claim lost");
            MessageDigest sha = MessageDigest.getInstance("SHA-256");
            byte[] hash = sha.digest(sha.digest(core.secret.getBytes(StandardCharsets.US_ASCII)));
            StringBuilder expected = new StringBuilder();
            for (byte b : hash) expected.append(String.format(java.util.Locale.ROOT, "%02x", b & 255));
            check(expected.toString().equals(fingerprint), "confirmation fingerprint");
            String stored = new String(Files.readAllBytes(state.toPath()), StandardCharsets.ISO_8859_1);
            for (String value : new String[]{core.device, core.secret, MANUAL, core.pair.toString()}) {
                check(!stored.contains(value), "unexpected plaintext");
            }
            rejects(() -> first.claim(MANUAL));
            rejects(first::reconnect);
            core.loseReply = true;
            try {
                first.bind();
                throw new AssertionError("missing interruption");
            } catch (IOException expectedFailure) {
                check(core.calls == 1, "bind request count");
            }
            DeviceBinding reopened = new DeviceBinding(state, alias, stop, core);
            check(reopened.localRecord() == DeviceBinding.LocalRecord.BIND_ATTEMPT, "binding attempt lost");
            rejects(reopened::bind);
            ControlledDeviceReportClient stream = reopened.reconnect();
            check(new JSONObject(stream.connectFrame()).getLong("generation") == 1, "initial generation");
            DeviceBinding restored = new DeviceBinding(state, alias, stop, core);
            ControlledDeviceReportClient newer = restored.reconnect();
            check(new JSONObject(newer.connectFrame()).getLong("generation") == 2, "counter not restored");
            check(core.calls == 1, "binding was replayed");
            rejects(stream::heartbeatFrame);
            core.cancelled = true;
            rejects(restored::reconnect);
            rejects(newer::heartbeatFrame);
            restored.discard();
            check(!state.exists(), "record not removed");
            check(!keys().containsAlias(alias), "key not removed");
            rejects(restored::reconnect);
            core = new Endpoint();
            DeviceBinding replacement = new DeviceBinding(state, alias, stop, core);
            check(!replacement.claim(MANUAL).equals(fingerprint), "replacement reuses old identity");
            replacement.bind();
            ControlledDeviceReportClient active = replacement.reconnect();
            byte[] saved = Files.readAllBytes(state.toPath());
            byte[] broken = Arrays.copyOf(saved, saved.length / 2);
            Files.write(state.toPath(), broken);
            rejects(replacement::localRecord);
            rejects(replacement::reconnect);
            rejects(active::heartbeatFrame);
            Files.delete(state.toPath());
            rejects(replacement::localRecord);
            rejects(() -> replacement.claim(MANUAL));
            Files.write(state.toPath(), saved);
            keys().deleteEntry(alias);
            rejects(replacement::localRecord);
            rejects(() -> replacement.claim(MANUAL));
            rejects(replacement::reconnect);
            check(!keys().containsAlias(alias), "a missing key must not be regenerated on read");
            replacement.discard();
            stop.stop();
            rejects(() -> replacement.claim(MANUAL));
            check(!state.exists(), "stopped client created a new record");
        } finally {
            if (keys().containsAlias(alias)) keys().deleteEntry(alias);
            Files.deleteIfExists(state.toPath());
            Files.deleteIfExists(marker.toPath());
            Files.delete(dir.toPath());
        }
    }

    private static void checkInterruptedClaim(Context context) throws Exception {
        File dir = Files.createTempDirectory(context.getNoBackupFilesDir().toPath(), "test_claim_status_").toFile();
        File path = new File(dir, "record");
        File marker = new File(dir, "stop");
        String alias = "test_tankei_" + UUID.randomUUID();
        Endpoint core = new Endpoint();
        LocalStop gate = new LocalStop(marker, () -> true);
        DeviceBinding slot = new DeviceBinding(path, alias, gate, core);
        try {
            core.loseClaim = true;
            core.pending = true;
            rejects(() -> slot.claim(MANUAL));
            DeviceBinding recovered = new DeviceBinding(path, alias, gate, core);
            check(recovered.localRecord() == DeviceBinding.LocalRecord.CLAIM, "unanswered claim not retained");
            rejects(() -> recovered.claim(MANUAL));
            check(recovered.review().phase() == DeviceBinding.Phase.PENDING, "lost pending reference");
            String fingerprint = recovered.review().fingerprint();
            check(fingerprint.matches("[a-f0-9]{64}"), "missing fingerprint");
            check(!recovered.review().toString().contains(fingerprint), "fingerprint in debug view");
            check(recovered.bind() == DeviceBinding.Phase.PENDING, "premature binding");
            check(core.claims == 1 && core.calls == 0, "replayed pending request");
            DeviceBinding reopened = new DeviceBinding(path, alias, gate, core);
            core.pending = false;
            core.wrongReference = true;
            rejects(reopened::bind);
            check(core.calls == 0, "accepted a different reference");
            core.wrongReference = false;
            check(reopened.review().phase() == DeviceBinding.Phase.CONFIRMED, "approval unavailable");
            check(fingerprint.equals(reopened.review().fingerprint()), "device identity changed");
            check(reopened.bind() == DeviceBinding.Phase.BOUND, "approved device could not bind");
            rejects(reopened::bind);
            check(core.claims == 1 && core.calls == 1, "duplicate binding");
            check(reopened.review().phase() == DeviceBinding.Phase.BOUND, "binding not readable");
            core.cancelled = true;
            rejects(reopened::review);
            rejects(reopened::reconnect);
        } finally {
            slot.discard();
            Files.deleteIfExists(marker.toPath());
            Files.delete(dir.toPath());
        }
    }

    private static void checkStopReceipt(Context context) throws Exception {
        File dir = Files.createTempDirectory(context.getNoBackupFilesDir().toPath(), "test_stop_receipt_").toFile();
        File file = new File(dir, "record");
        File marker = new File(dir, "stop");
        String alias = "test_tankei_" + UUID.randomUUID();
        LocalStop gate = new LocalStop(marker, () -> true);
        Endpoint core = new Endpoint();
        DeviceBinding slot = new DeviceBinding(file, alias, gate, core);
        class Receipt implements DeviceBinding.StopEndpoint {
            DeviceBinding.RemoteStop state = DeviceBinding.RemoteStop.ACTIVE;
            int writes;
            boolean lose;

            @Override public DeviceBinding.RemoteStop inspect(UUID pair, String device, String secret) {
                check(pair.equals(core.pair) && device.equals(core.device) && secret.equals(core.secret),
                        "wrong stop target");
                return state;
            }

            @Override public void confirm(UUID pair, String device, String secret) throws IOException {
                check(pair.equals(core.pair) && device.equals(core.device) && secret.equals(core.secret),
                        "wrong confirmation target");
                check(marker.isFile() && marker.length() == 0, "acknowledged before durable marker");
                writes++;
                state = DeviceBinding.RemoteStop.STOPPED;
                if (lose) throw new IOException("test lost receipt");
            }
        }
        Receipt remote = new Receipt();
        try {
            slot.claim(MANUAL);
            slot.bind();
            ControlledDeviceReportClient client = slot.reconnect();
            check(slot.syncStop(remote) == DeviceBinding.StopResult.ACTIVE, "incorrect active state");
            check(remote.writes == 0, "unsolicited acknowledgement");
            remote.state = DeviceBinding.RemoteStop.REQUESTED;
            DeviceBinding unavailable = new DeviceBinding(file, alias,
                    new LocalStop(null, () -> true), core);
            check(unavailable.syncStop(remote) == DeviceBinding.StopResult.UNCONFIRMED, "missing local stop");
            check(remote.writes == 0, "acknowledged storage error");
            remote.lose = true;
            check(slot.syncStop(remote) == DeviceBinding.StopResult.UNCONFIRMED, "lost receipt reported");
            rejects(client::heartbeatFrame);
            check(remote.writes == 1, "missing acknowledgement");
            DeviceBinding resumed = new DeviceBinding(file, alias, new LocalStop(marker, () -> true), core);
            check(resumed.syncStop(remote) == DeviceBinding.StopResult.CONFIRMED, "reconcile receipt");
            check(remote.writes == 1, "replayed acknowledgement");
            rejects(resumed::reconnect);
            remote.lose = false;
            remote.state = DeviceBinding.RemoteStop.ACTIVE;
            check(resumed.syncStop(remote) == DeviceBinding.StopResult.CONFIRMED, "local stop not reported");
            check(remote.writes == 2 && remote.state == DeviceBinding.RemoteStop.STOPPED, "local stop lost");
            rejects(resumed::reconnect);
            slot.discard();
            Files.delete(marker.toPath());
            LocalStop restarted = new LocalStop(marker, () -> true);
            DeviceBinding interrupted = new DeviceBinding(file, alias, restarted, core);
            interrupted.claim(MANUAL);
            core.loseReply = true;
            rejects(interrupted::bind);
            remote.state = DeviceBinding.RemoteStop.REQUESTED;
            DeviceBinding reopened = new DeviceBinding(file, alias, restarted, core);
            check(reopened.syncStop(remote) == DeviceBinding.StopResult.CONFIRMED, "missing bind reply");
            check(remote.writes == 3 && core.calls == 2, "replayed bind while stopped");
            rejects(reopened::reconnect);
        } finally {
            slot.discard();
            Files.deleteIfExists(marker.toPath());
            Files.delete(dir.toPath());
        }
    }

    // Deliberately outlives one instrumentation process; no endpoint or token is logged.
    static void probe(Context context, String phase) throws Exception {
        File root = context.getNoBackupFilesDir();
        File path = new File(root, "test_binding_restart");
        String alias = "test_tankei_restart_v1";
        LocalStop gate = new LocalStop(new File(root, "test_binding_stop"), () -> true);
        DeviceBinding slot = new DeviceBinding(path, alias, gate, new DeviceBinding.Endpoint() {
            private final UUID candidate = UUID.randomUUID();
            @Override public UUID claim(String code, String device, String secret) {
                return candidate;
            }
            @Override public DeviceBinding.Claim status(String device, String secret) {
                return new DeviceBinding.Claim(candidate, DeviceBinding.Phase.CONFIRMED);
            }
            @Override public UUID bind(UUID pair, String device, String secret) {
                return resolve(pair, device, secret);
            }
            @Override public UUID resolve(UUID pair, String device, String secret) {
                return UUID.nameUUIDFromBytes((pair.toString() + device + secret).getBytes(StandardCharsets.UTF_8));
            }
        });
        switch (phase) {
            case "seed" -> {
                slot.claim(MANUAL);
                slot.bind();
                check(generation(slot) == 1, "new generation");
            }
            case "reopen" -> check(generation(slot) == 2, "reopen must advance");
            case "upgrade" -> check(generation(slot) == 3, "upgrade must advance");
            case "cleared" -> {
                check(!path.exists() && !keys().containsAlias(alias), "identity survived data reset");
                rejects(slot::reconnect);
            }
            case "discard" -> slot.discard();
            default -> throw new IllegalArgumentException("unknown test mode");
        }
    }

    private static long generation(DeviceBinding slot) throws Exception {
        return new JSONObject(slot.reconnect().connectFrame()).getLong("generation");
    }

    private static KeyStore keys() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        return store;
    }

    private static String decode(String value) throws Exception {
        int width = 288;
        BitMatrix image = new QRCodeWriter().encode(value, BarcodeFormat.QR_CODE, width, width);
        int[] pixels = new int[width * width];
        for (int y = 0; y < width; y++) {
            for (int x = 0; x < width; x++) pixels[y * width + x] = image.get(x, y) ? 0xff000000 : 0xffffffff;
        }
        return PairingCode.fromPixels(pixels, width, width);
    }

    private interface Action { void run() throws Exception; }

    private static void rejects(Action action) throws Exception {
        try {
            action.run();
            throw new AssertionError("operation should be rejected");
        } catch (IllegalArgumentException | IllegalStateException | IOException expected) {
            // No acceptance when state is absent or unreadable.
        }
    }

    private static void check(boolean condition, String label) {
        if (!condition) throw new AssertionError(label);
    }
}

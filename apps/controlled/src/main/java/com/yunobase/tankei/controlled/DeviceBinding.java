package com.yunobase.tankei.controlled;

import android.content.Context;
import android.util.Base64;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.util.Arrays;
import java.util.Locale;
import java.util.UUID;

/** One device slot, used off the UI thread. The owner decision belongs only to Core. */
final class DeviceBinding {
    enum Phase { PENDING, CONFIRMED, BOUND }
    enum LocalRecord { EMPTY, CLAIM, BIND_ATTEMPT }
    record Claim(UUID pair, Phase phase) {
        @Override public String toString() { return "Claim[" + phase + "]"; }
    }
    record Review(Phase phase, String fingerprint) {
        @Override public String toString() { return "Review[" + phase + "]"; }
    }

    interface Endpoint {
        UUID claim(String manual, String device, String secret) throws IOException;
        Claim status(String device, String secret) throws IOException;
        UUID bind(UUID pair, String device, String secret) throws IOException;
        UUID resolve(UUID pair, String device, String secret) throws IOException;
    }

    enum RemoteStop { ACTIVE, REQUESTED, STOPPED }
    enum StopResult { ACTIVE, UNCONFIRMED, CONFIRMED }

    interface StopEndpoint {
        RemoteStop inspect(UUID pair, String device, String secret) throws IOException;
        void confirm(UUID pair, String device, String secret) throws IOException;
    }

    // Never lock the local stop button across disk or endpoint operations.
    private static final Object WRITER = new Object();
    private static final String ALIAS = "tankei.node.binding.v1";
    private final BindingVault vault;
    private final LocalStop stop;
    private final Endpoint endpoint;

    static DeviceBinding open(Context context, Endpoint endpoint) throws IOException {
        File dir = context.getNoBackupFilesDir();
        if (dir == null || !dir.isDirectory()) throw new IOException("private storage unavailable");
        return new DeviceBinding(new File(dir, "binding-v1"), ALIAS, ControlledApplication.localStop(), endpoint);
    }

    DeviceBinding(File path, String alias, LocalStop stop, Endpoint endpoint) {
        this.vault = new BindingVault(path, alias);
        this.stop = stop;
        this.endpoint = endpoint;
    }

    LocalRecord localRecord() throws IOException {
        synchronized (WRITER) {
            if (!vault.occupied()) return LocalRecord.EMPTY;
            return load().attempted ? LocalRecord.BIND_ATTEMPT : LocalRecord.CLAIM;
        }
    }

    String claim(String code) throws IOException {
        String manual = PairingCode.manual(code);
        synchronized (WRITER) {
            stop.requireReporting();
            vault.initialize();
            byte[] key = new byte[32];
            new SecureRandom().nextBytes(key);
            Record record = new Record();
            record.device = "device-" + UUID.randomUUID().toString().replace("-", "");
            record.secret = Base64.encodeToString(key, Base64.URL_SAFE | Base64.NO_PADDING | Base64.NO_WRAP);
            Arrays.fill(key, (byte) 0);
            // Save the attempt first. A lost reply cannot trigger another claim.
            persist(record);
            stop.requireReporting();
            record.pair = required(endpoint.claim(manual, record.device, record.secret));
            persist(record);
            return fingerprint(record.secret);
        }
    }

    Review review() throws IOException {
        synchronized (WRITER) {
            stop.requireReporting();
            try {
                Record record = load();
                return new Review(checkClaim(record), fingerprint(record.secret));
            } catch (IOException | IllegalStateException unavailable) {
                stop.invalidateStreams();
                throw unavailable;
            }
        }
    }

    private Phase checkClaim(Record record) throws IOException {
        Claim claim = endpoint.status(record.device, record.secret);
        stop.requireReporting();
        if (claim == null || claim.phase() == null) throw new IOException("claim unavailable");
        UUID pair = required(claim.pair());
        if ((record.pair != null && !record.pair.equals(pair)) ||
                record.attempted != (claim.phase() == Phase.BOUND)) {
            throw new IOException("claim not reconciled");
        }
        // A lost claim reply leaves a device key but no reference. Never resubmit the invitation.
        if (record.pair == null) {
            record.pair = pair;
            persist(record);
        }
        return claim.phase();
    }

    Phase bind() throws IOException {
        synchronized (WRITER) {
            stop.requireReporting();
            Record record = load();
            if (record.attempted) throw new IllegalStateException("cannot bind");
            if (checkClaim(record) == Phase.PENDING) return Phase.PENDING;
            record.attempted = true;
            persist(record);
            stop.requireReporting();
            record.binding = required(endpoint.bind(record.pair, record.device, record.secret));
            persist(record);
            stop.requireReporting();
            return Phase.BOUND;
        }
    }

    ControlledDeviceReportClient reconnect() throws IOException {
        synchronized (WRITER) {
            stop.invalidateStreams();
            stop.requireReporting();
            Record record = load();
            if (!record.attempted || record.generation >= 9_007_199_254_740_991L) {
                throw new IllegalStateException("cannot reconnect");
            }
            UUID original = required(endpoint.resolve(record.pair, record.device, record.secret));
            if (record.binding != null && !record.binding.equals(original)) {
                throw new IllegalStateException("binding changed");
            }
            record.binding = original;
            record.generation++;
            persist(record);
            stop.requireReporting();
            return new ControlledDeviceReportClient(record.device, original.toString(),
                    record.generation, record.secret, stop);
        }
    }

    /** A safety-only exchange; it cannot create or resume a report stream. */
    StopResult syncStop(StopEndpoint remote) {
        synchronized (WRITER) {
            try {
                Record record = load();
                if (record.pair == null || !record.attempted) throw new IOException("unbound");
                RemoteStop requested = remote.inspect(record.pair, record.device, record.secret);
                if (requested == null) throw new IOException("unavailable");
                if (requested == RemoteStop.ACTIVE && stop.state() == LocalStop.State.NOT_REQUESTED) {
                    return StopResult.ACTIVE;
                }
                stop.invalidateStreams();
                // The persisted local latch is authoritative even if the original response was lost.
                if (stop.stop() != LocalStop.State.STOPPED) return StopResult.UNCONFIRMED;
                if (requested != RemoteStop.STOPPED) {
                    remote.confirm(record.pair, record.device, record.secret);
                    if (remote.inspect(record.pair, record.device, record.secret) != RemoteStop.STOPPED) {
                        return StopResult.UNCONFIRMED;
                    }
                }
                return StopResult.CONFIRMED;
            } catch (IOException | IllegalStateException unavailable) {
                stop.invalidateStreams();
                return StopResult.UNCONFIRMED;
            }
        }
    }

    void discard() throws IOException {
        synchronized (WRITER) {
            stop.invalidateStreams();
            vault.discard();
        }
    }

    private static final class Record {
        String device;
        String secret;
        UUID pair;
        boolean attempted;
        UUID binding;
        long generation;
    }

    private static UUID required(UUID value) throws IOException {
        if (value == null || (value.getMostSignificantBits() | value.getLeastSignificantBits()) == 0) {
            throw new IOException("binding unavailable");
        }
        return value;
    }

    private void persist(Record record) throws IOException {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (DataOutputStream out = new DataOutputStream(bytes)) {
            out.writeByte(1);
            out.writeUTF(record.device);
            out.writeUTF(record.secret);
            out.writeUTF(record.pair == null ? "" : record.pair.toString());
            out.writeBoolean(record.attempted);
            out.writeUTF(record.binding == null ? "" : record.binding.toString());
            out.writeLong(record.generation);
        }
        vault.write(bytes.toByteArray());
    }

    private Record load() throws IOException {
        byte[] clear = vault.read();
        try (DataInputStream in = new DataInputStream(new ByteArrayInputStream(clear))) {
            if (in.readUnsignedByte() != 1) throw new IOException("record version");
            Record record = new Record();
            record.device = in.readUTF();
            record.secret = in.readUTF();
            String pair = in.readUTF();
            if (!pair.isEmpty()) record.pair = required(UUID.fromString(pair));
            record.attempted = in.readBoolean();
            String binding = in.readUTF();
            if (!binding.isEmpty()) record.binding = required(UUID.fromString(binding));
            record.generation = in.readLong();
            if (in.read() != -1 || record.generation < 0 || (record.attempted && record.pair == null)
                    || (record.generation > 0 && record.binding == null)) throw new IOException("record invalid");
            return record;
        } catch (IllegalArgumentException failure) {
            throw new IOException("record invalid");
        } finally {
            Arrays.fill(clear, (byte) 0);
        }
    }

    private static String fingerprint(String secret) {
        try {
            MessageDigest sha = MessageDigest.getInstance("SHA-256");
            byte[] digest = sha.digest(sha.digest(secret.getBytes(StandardCharsets.US_ASCII)));
            StringBuilder hex = new StringBuilder(64);
            for (byte b : digest) hex.append(String.format(Locale.ROOT, "%02x", b & 255));
            return hex.toString();
        } catch (NoSuchAlgorithmException failure) {
            throw new IllegalStateException("digest unavailable");
        }
    }
}

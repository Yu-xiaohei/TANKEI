package com.yunobase.tankei.controlled;

import android.util.Base64;
import android.util.JsonReader;
import android.util.JsonToken;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.Proxy;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.cert.CertificateFactory;
import java.util.HashMap;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManagerFactory;

/** Test APK only. The Android emulator maps this one IP to host loopback. */
final class test_device_https_endpoint implements DeviceBinding.Endpoint, DeviceBinding.StopEndpoint {
    private final int port;
    private final SSLSocketFactory sockets;
    volatile boolean dropClaimReply;
    volatile boolean dropBindReply;
    volatile boolean dropStopReply;

    test_device_https_endpoint(int port, String certificate) throws Exception {
        if (port < 49152 || port > 65535) throw new IOException("test port");
        this.port = port;
        KeyStore roots = KeyStore.getInstance(KeyStore.getDefaultType());
        roots.load(null, null);
        byte[] der = Base64.decode(certificate, Base64.URL_SAFE | Base64.NO_WRAP);
        roots.setCertificateEntry("fixture", CertificateFactory.getInstance("X.509")
                .generateCertificate(new ByteArrayInputStream(der)));
        TrustManagerFactory managers = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        managers.init(roots);
        SSLContext context = SSLContext.getInstance("TLS");
        context.init(null, managers.getTrustManagers(), null);
        sockets = context.getSocketFactory();
    }

    private byte[] post(String path, String proof, byte[] data, String type, int limit) throws IOException {
        URL url = new URL("https", "10.0.2.2", port, path);
        HttpsURLConnection conn = (HttpsURLConnection) url.openConnection(Proxy.NO_PROXY);
        conn.setSSLSocketFactory(sockets);
        conn.setInstanceFollowRedirects(false);
        conn.setConnectTimeout(6000);
        conn.setReadTimeout(10000);
        conn.setUseCaches(false);
        conn.setRequestMethod("POST");
        conn.setRequestProperty("Content-Type", "application/json");
        conn.setRequestProperty("Authorization", "Bearer " + proof);
        conn.setFixedLengthStreamingMode(data.length);
        conn.setDoOutput(true);
        try {
            try (var out = conn.getOutputStream()) {
                out.write(data);
            }
            if (conn.getResponseCode() != 200 || !type.equals(conn.getContentType())
                    || !"no-store".equals(conn.getHeaderField("Cache-Control"))) {
                throw new IOException("unexpected fixture response");
            }
            try (InputStream in = conn.getInputStream()) {
                ByteArrayOutputStream bytes = new ByteArrayOutputStream();
                byte[] chunk = new byte[1024];
                for (int n; (n = in.read(chunk)) != -1;) {
                    if (bytes.size() + n > limit) throw new IOException("oversize response");
                    bytes.write(chunk, 0, n);
                }
                return bytes.toByteArray();
            }
        } finally {
            conn.disconnect();
        }
    }

    byte[] readImage(String proof) throws IOException {
        return post("/test/qr", proof, "{}".getBytes(StandardCharsets.UTF_8), "image/png", 65536);
    }

    private Map<String, String> exchange(String action, String device, String secret, UUID pair, String code,
                                         String... fields) throws IOException {
        JSONObject data = new JSONObject();
        try {
            data.put("device_id", device);
            if (code != null) data.put("code", code);
            if (pair != null) data.put("pair_ref", pair.toString());
        } catch (JSONException invalid) {
            throw new IOException("invalid request");
        }
        byte[] bytes = post("/v1/pairing/" + action, secret, data.toString().getBytes(StandardCharsets.UTF_8),
                "application/json", 1024);
        Map<String, String> reply = new HashMap<>();
        try (JsonReader reader = new JsonReader(new InputStreamReader(
                new ByteArrayInputStream(bytes), StandardCharsets.UTF_8))) {
            reader.beginObject();
            while (reader.hasNext()) {
                String name = reader.nextName();
                if (reader.peek() != JsonToken.STRING || reply.containsKey(name)) {
                    throw new IOException("invalid response");
                }
                reply.put(name, reader.nextString());
            }
            reader.endObject();
            if (reader.peek() != JsonToken.END_DOCUMENT || !reply.keySet().equals(Set.of(fields))) {
                throw new IOException("response schema");
            }
        }
        return reply;
    }

    private static UUID reference(String raw) throws IOException {
        try {
            UUID id = UUID.fromString(raw);
            if (id.toString().equals(raw) && !id.equals(new UUID(0, 0))) return id;
        } catch (IllegalArgumentException invalid) {
            // Never include a raw server value in the instrumentation log.
        }
        throw new IOException("invalid reference");
    }

    @Override public UUID claim(String code, String device, String secret) throws IOException {
        var result = exchange("claim", device, secret, null, code, "state", "pair_ref");
        if (!"pending".equals(result.get("state"))) throw new IOException("claim state");
        if (dropClaimReply) {
            dropClaimReply = false;
            throw new IOException("lost claim");
        }
        return reference(result.get("pair_ref"));
    }

    @Override public DeviceBinding.Claim status(String device, String secret) throws IOException {
        var result = exchange("claim-status", device, secret, null, null, "state", "pair_ref");
        DeviceBinding.Phase phase = switch (result.get("state")) {
            case "pending" -> DeviceBinding.Phase.PENDING;
            case "confirmed" -> DeviceBinding.Phase.CONFIRMED;
            case "bound" -> DeviceBinding.Phase.BOUND;
            default -> throw new IOException("unknown claim");
        };
        return new DeviceBinding.Claim(reference(result.get("pair_ref")), phase);
    }

    private UUID binding(String action, UUID pair, String device, String secret) throws IOException {
        var result = exchange(action, device, secret, pair, null, "state", "binding_ref");
        if (!"bound".equals(result.get("state"))) throw new IOException("binding state");
        return reference(result.get("binding_ref"));
    }

    @Override public UUID bind(UUID pair, String device, String secret) throws IOException {
        UUID confirmed = binding("bind", pair, device, secret);
        if (dropBindReply) {
            dropBindReply = false;
            throw new IOException("lost binding reply");
        }
        return confirmed;
    }

    @Override public UUID resolve(UUID pair, String device, String secret) throws IOException {
        return binding("restore", pair, device, secret);
    }

    @Override public DeviceBinding.RemoteStop inspect(UUID pair, String device, String secret) throws IOException {
        var result = exchange("stop-status", device, secret, pair, null, "state");
        return switch (result.get("state")) {
            case "bound" -> DeviceBinding.RemoteStop.ACTIVE;
            case "stop_requested" -> DeviceBinding.RemoteStop.REQUESTED;
            case "stopped" -> DeviceBinding.RemoteStop.STOPPED;
            default -> throw new IOException("unknown stop status");
        };
    }

    @Override public void confirm(UUID pair, String device, String secret) throws IOException {
        var result = exchange("local-stop", device, secret, pair, null, "state");
        if (!"stopped".equals(result.get("state"))) throw new IOException("missing stop");
        if (dropStopReply) {
            dropStopReply = false;
            throw new IOException("lost receipt");
        }
    }
}

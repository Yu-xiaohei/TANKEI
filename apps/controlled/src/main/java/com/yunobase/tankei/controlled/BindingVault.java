package com.yunobase.tankei.controlled;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import java.util.Arrays;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Small installation-local envelope. Access is serialized by DeviceBinding. */
final class BindingVault {
    private static final String PROVIDER = "AndroidKeyStore";
    private static final int IV_BYTES = 12;
    private static final int MAX_BYTES = 1024;
    private final AtomicFile file;
    private final String alias;

    BindingVault(File path, String alias) {
        file = new AtomicFile(path);
        this.alias = alias;
    }

    private static KeyStore keys() throws GeneralSecurityException, IOException {
        KeyStore store = KeyStore.getInstance(PROVIDER);
        store.load(null);
        return store;
    }

    boolean occupied() throws IOException {
        try {
            return file.getBaseFile().exists() || keys().containsAlias(alias);
        } catch (GeneralSecurityException failure) {
            throw new IOException("cannot inspect device key");
        }
    }

    void initialize() throws IOException {
        try {
            if (occupied()) {
                throw new IllegalStateException("existing enrollment");
            }
            KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, PROVIDER);
            generator.init(new KeyGenParameterSpec.Builder(alias,
                    KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .setKeySize(256).build());
            generator.generateKey();
        } catch (GeneralSecurityException failure) {
            throw new IOException("device key unavailable");
        }
    }

    private Cipher cipher(int mode, byte[] iv) throws GeneralSecurityException, IOException {
        SecretKey key = (SecretKey) keys().getKey(alias, null);
        if (key == null) throw new IOException("device key absent");
        Cipher engine = Cipher.getInstance("AES/GCM/NoPadding");
        if (mode == Cipher.ENCRYPT_MODE) engine.init(mode, key);
        else engine.init(mode, key, new GCMParameterSpec(128, iv));
        engine.updateAAD(alias.getBytes(StandardCharsets.UTF_8));
        return engine;
    }

    byte[] read() throws IOException {
        try (FileInputStream in = file.openRead()) {
            long length = in.getChannel().size();
            if (length < IV_BYTES + 16 || length > MAX_BYTES) throw new IOException("invalid record");
            byte[] iv = new byte[IV_BYTES];
            byte[] body = new byte[(int) length - IV_BYTES];
            java.io.DataInputStream data = new java.io.DataInputStream(in);
            data.readFully(iv);
            data.readFully(body);
            if (in.read() != -1) throw new IOException("record changed");
            return cipher(Cipher.DECRYPT_MODE, iv).doFinal(body);
        } catch (GeneralSecurityException failure) {
            throw new IOException("cannot verify device record");
        }
    }

    void write(byte[] clear) throws IOException {
        try {
            Cipher engine = cipher(Cipher.ENCRYPT_MODE, null);
            byte[] body = engine.doFinal(clear);
            byte[] iv = engine.getIV();
            if (iv.length != IV_BYTES || iv.length + body.length > MAX_BYTES) throw new IOException("record size");
            FileOutputStream out = file.startWrite();
            try {
                out.write(iv);
                out.write(body);
                out.getFD().sync();
                file.finishWrite(out);
            } catch (IOException | RuntimeException failure) {
                file.failWrite(out);
                throw failure;
            }
            // AtomicFile.finishWrite may log a failed rename instead of throwing.
            byte[] verified = read();
            try {
                if (!Arrays.equals(clear, verified)) throw new IOException("device record not committed");
            } finally {
                Arrays.fill(verified, (byte) 0);
            }
        } catch (GeneralSecurityException failure) {
            throw new IOException("cannot protect device record");
        } finally {
            Arrays.fill(clear, (byte) 0);
        }
    }

    void discard() throws IOException {
        try {
            KeyStore store = keys();
            if (store.containsAlias(alias)) store.deleteEntry(alias);
            file.delete();
            if (file.getBaseFile().exists() || store.containsAlias(alias)) throw new IOException("discard failed");
        } catch (GeneralSecurityException failure) {
            throw new IOException("cannot remove device key");
        }
    }
}

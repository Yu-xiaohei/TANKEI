package com.yunobase.tankei.controlled;

import com.google.zxing.BinaryBitmap;
import com.google.zxing.LuminanceSource;
import com.google.zxing.RGBLuminanceSource;
import com.google.zxing.ReaderException;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;

import java.util.regex.Pattern;

/** Only an invitation, never a URL, command, server selection, or proof of ownership. */
final class PairingCode {
    private static final String PREFIX = "TANKEI:1:";
    private static final Pattern CODE = Pattern.compile("[A-Z2-7]{4}(?:-[A-Z2-7]{4}){7}");
    private static final Pattern RAW = Pattern.compile("[A-Z2-7]{32}");

    private PairingCode() {}

    static String manual(String code) {
        if (code == null || !CODE.matcher(code).matches()) throw new IllegalArgumentException("code");
        return code;
    }

    static String fromPixels(int[] pixels, int width, int height) {
        if (pixels == null || width < 32 || height < 32 || width > 2048 || height > 2048
                || width * height != pixels.length) throw new IllegalArgumentException("image");
        return decode(new RGBLuminanceSource(width, height, pixels));
    }

    static String decode(LuminanceSource source) {
        String payload;
        try {
            payload = new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(source))).getText();
        } catch (ReaderException invalid) {
            throw new IllegalArgumentException("unreadable QR");
        }
        if (payload == null || !payload.startsWith(PREFIX)) throw new IllegalArgumentException("format");
        String raw = payload.substring(PREFIX.length());
        if (!RAW.matcher(raw).matches()) throw new IllegalArgumentException("code");
        StringBuilder grouped = new StringBuilder(39);
        for (int i = 0; i < raw.length(); i += 4) {
            if (i != 0) grouped.append('-');
            grouped.append(raw, i, i + 4);
        }
        return manual(grouped.toString());
    }
}

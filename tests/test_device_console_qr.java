package com.yunobase.tankei.controlled;

import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.DataInputStream;
import java.nio.charset.StandardCharsets;

import javax.imageio.ImageIO;

/** Decode the isolated HTTPS invitation using the same parser as TANKEI Node. */
public final class test_device_console_qr {
    public static void main(String[] args) throws Exception {
        DataInputStream input = new DataInputStream(System.in);
        byte[] manual = new byte[39];
        input.readFully(manual);
        byte[] png = input.readNBytes(65537);
        if (png.length > 65536) throw new AssertionError("Unexpected invitation size");
        ImageIO.setUseCache(false);
        BufferedImage image = ImageIO.read(new ByteArrayInputStream(png));
        int w = image.getWidth();
        int h = image.getHeight();
        String decoded = PairingCode.fromPixels(image.getRGB(0, 0, w, h, null, 0, w), w, h);
        if (!decoded.equals(PairingCode.manual(new String(manual, StandardCharsets.US_ASCII)))) {
            throw new AssertionError("Pairing channels disagree");
        }
    }
}

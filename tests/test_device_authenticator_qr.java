import com.google.zxing.BinaryBitmap;
import com.google.zxing.RGBLuminanceSource;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.DataInputStream;
import java.nio.charset.StandardCharsets;
import javax.imageio.ImageIO;

/** Read only the synthetic URI and PNG from a pipe. Never print either. */
public final class test_device_authenticator_qr {
    public static void main(String[] args) throws Exception {
        DataInputStream input = new DataInputStream(System.in);
        String expected = new String(input.readNBytes(input.readUnsignedShort()), StandardCharsets.UTF_8);
        ImageIO.setUseCache(false);
        BufferedImage image = ImageIO.read(new ByteArrayInputStream(input.readNBytes(65536)));
        int width = image.getWidth();
        int height = image.getHeight();
        RGBLuminanceSource pixels = new RGBLuminanceSource(width, height,
                image.getRGB(0, 0, width, height, null, 0, width));
        String actual = new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(pixels))).getText();
        if (!expected.equals(actual)) throw new AssertionError("QR and setup disagree");
    }
}

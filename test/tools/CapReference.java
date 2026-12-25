// Reference oracle for CAP load images.
//
// Prints, for a CAP file, what the reference library builds from it:
// pro.javacard:capfile, the same code GlobalPlatformPro loads with
// (CAPFile.getCode()). test/tests_native/test_gp.py pins the load
// image of test/fixtures/gp/memorycard.cap to the sha256 printed here,
// and tools/gp/capimage.py is checked to produce the same bytes.
//
//   javac -cp <capfile.jar> test/tools/CapReference.java
//   java -cp test/tools:<capfile.jar> CapReference <file.cap>
//
// with capfile.jar = pro.javacard:capfile (the version the tests were
// pinned with is 26.11.25, from Maven Central).

import pro.javacard.capfile.CAPFile;

import java.nio.file.Files;
import java.nio.file.Paths;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;

public class CapReference {
    public static void main(String[] args) throws Exception {
        CAPFile cap = CAPFile.fromBytes(Files.readAllBytes(Paths.get(args[0])));
        byte[] image = cap.getCode();
        System.out.println("package AID:  " + cap.getPackageAID().toString().replace(" ", ""));
        System.out.println("applet AIDs:  " + cap.getAppletAIDs().toString().replace(" ", ""));
        System.out.println("pkg version:  " + cap.getPackageVersion());
        System.out.println("length:       " + image.length + " bytes");
        // component tags in the order the image carries them
        List<String> tags = new ArrayList<>();
        for (int pos = 0; pos < image.length; pos += 3 + ((image[pos + 1] & 0xFF) << 8 | image[pos + 2] & 0xFF)) {
            tags.add(String.format("%02X", image[pos]));
        }
        System.out.println("components:   " + String.join(",", tags));
        System.out.println("sha256:       " + HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(image)));
    }
}

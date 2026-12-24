// KAT generator: composes primitives exactly as GlobalPlatformPro does
// (martinpaljak/GlobalPlatformPro @ 5d8b0960265cd3b7f598e479f90b160be59ea519):
//   GPCrypto.scp03_kdf_blocka / scp03_kdf (GPCrypto.java:216-245)
//   PlaintextKeys.deriveSessionKeySCP02 (PlaintextKeys.java:346-355)
//   GPCrypto.mac_3des / mac_des_3des / des_ecb / des3_cbc / des_cbc (GPCrypto.java:138-190)
//   SCP02Wrapper.wrap (SCP02Wrapper.java:74-116), SCP03Wrapper.wrap (SCP03Wrapper.java:75-107)
// Test keys are synthetic public values (not fleet keys).
import org.bouncycastle.crypto.engines.AESEngine;
import org.bouncycastle.crypto.generators.KDFCounterBytesGenerator;
import org.bouncycastle.crypto.macs.CMac;
import org.bouncycastle.crypto.params.KDFCounterParameters;
import org.bouncycastle.crypto.params.KeyParameter;
import javax.crypto.Cipher;
import javax.crypto.spec.IvParameterSpec;
import javax.crypto.spec.SecretKeySpec;
import java.util.HexFormat;

public class GpKat {
    static final HexFormat H = HexFormat.of();
    static byte[] pad80(byte[] t, int bs) { int n = t.length % bs; int pad = n == 0 ? bs : bs - n; byte[] o = java.util.Arrays.copyOf(t, t.length + pad); o[t.length] = (byte) 0x80; return o; }
    static SecretKeySpec des3key(byte[] v) { if (v.length == 16) { byte[] d = new byte[24]; System.arraycopy(v, 0, d, 0, 16); System.arraycopy(v, 0, d, 16, 8); return new SecretKeySpec(d, "DESede"); } return new SecretKeySpec(v, "DESede"); }
    static byte[] resize_des(byte[] k, int n) { return n == 24 ? java.util.Arrays.copyOf(k, 24) : java.util.Arrays.copyOf(k, 8); }
    static byte[] des3_cbc(byte[] d, byte[] k, byte[] iv) throws Exception { Cipher c = Cipher.getInstance("DESede/CBC/NoPadding"); c.init(Cipher.ENCRYPT_MODE, des3key(k), new IvParameterSpec(iv)); return c.doFinal(d); }
    static byte[] des_cbc(byte[] d, byte[] k, byte[] iv) throws Exception { Cipher c = Cipher.getInstance("DES/CBC/NoPadding"); c.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(resize_des(k, 8), "DES"), new IvParameterSpec(iv)); return c.doFinal(d); }
    static byte[] des_ecb(byte[] d, byte[] k) throws Exception { Cipher c = Cipher.getInstance("DES/ECB/NoPadding"); c.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(resize_des(k, 8), "DES")); return c.doFinal(d); }
    static byte[] mac_3des(byte[] t, byte[] k, byte[] iv) throws Exception { byte[] g = des3_cbc(pad80(t, 8), k, iv); return java.util.Arrays.copyOfRange(g, g.length - 8, g.length); }
    static byte[] mac_des_3des(byte[] k, byte[] d, byte[] iv) throws Exception { byte[] p = pad80(d, 8); if (p.length > 8) { byte[] s = des_cbc(java.util.Arrays.copyOf(p, p.length - 8), k, iv); iv = java.util.Arrays.copyOfRange(s, s.length - 8, s.length); } byte[] g = des3_cbc(java.util.Arrays.copyOfRange(p, p.length - 8, p.length), k, iv); return java.util.Arrays.copyOfRange(g, g.length - 8, g.length); }
    static byte[] scp03_kdf_blocka(byte constant, int bits) { byte[] o = new byte[15]; o[11] = constant; o[12] = 0; o[13] = (byte) (bits >> 8); o[14] = (byte) bits; return o; }
    static byte[] scp03_kdf(byte[] key, byte constant, byte[] ctx, int bits) { CMac cmac = new CMac(AESEngine.newInstance()); KDFCounterBytesGenerator kdf = new KDFCounterBytesGenerator(cmac); kdf.init(new KDFCounterParameters(key, scp03_kdf_blocka(constant, bits), ctx, 8)); byte[] o = new byte[bits / 8]; kdf.generateBytes(o, 0, o.length); return o; }
    static byte[] aes_cmac(byte[] key, byte[] d, int bits) { CMac cmac = new CMac(AESEngine.newInstance()); cmac.init(new KeyParameter(key)); cmac.update(d, 0, d.length); byte[] o = new byte[cmac.getMacSize()]; cmac.doFinal(o, 0); return java.util.Arrays.copyOf(o, bits / 8); }
    static byte[] cat(byte[]... a) { int n = 0; for (byte[] x : a) n += x.length; byte[] o = new byte[n]; int i = 0; for (byte[] x : a) { System.arraycopy(x, 0, o, i, x.length); i += x.length; } return o; }
    static void p(String n, byte[] v) { System.out.println(n + "=" + H.formatHex(v)); }
    public static void main(String[] a) throws Exception {
        byte[] enc = H.parseHex("101112131415161718191A1B1C1D1E1F"), mac = H.parseHex("202122232425262728292A2B2C2D2E2F"), rmac = H.parseHex("303132333435363738393A3B3C3D3E3F"), dek = H.parseHex("404142434445464748494A4B4C4D4E4F");
        byte[] host = H.parseHex("0011223344556677"), card = H.parseHex("8899AABBCCDDEEFF");
        byte[] seq = H.parseHex("0001"), seq2 = H.parseHex("1234");
        System.out.println("# SCP02");
        byte[][] masters = {enc, mac, mac, dek};
        byte[][] consts = {{(byte)0x01,(byte)0x82},{(byte)0x01,(byte)0x01},{(byte)0x01,(byte)0x02},{(byte)0x01,(byte)0x81}};
        for (byte[] sc : new byte[][]{seq, seq2}) {
          byte[][] ks = new byte[4][];
          for (int i = 0; i < 4; i++) { byte[] dd = new byte[16]; dd[0]=consts[i][0]; dd[1]=consts[i][1]; dd[2]=sc[0]; dd[3]=sc[1]; ks[i] = des3_cbc(dd, masters[i], new byte[8]); }
          String tag = H.formatHex(sc);
          p("scp02."+tag+".s_enc", ks[0]); p("scp02."+tag+".s_mac", ks[1]); p("scp02."+tag+".s_rmac", ks[2]); p("scp02."+tag+".s_dek", ks[3]);
          // The SCP02 card challenge is the sequence counter followed by six random bytes, and
          // the counter is part of what both cryptograms are computed over: the reference reads
          // sequence (2) + card challenge (8) from the INITIALIZE UPDATE response.
          byte[] card8 = cat(sc, H.parseHex("8899AABBCCDD"));
          byte[] cc = mac_3des(cat(host, card8), ks[0], new byte[8]); byte[] hc = mac_3des(cat(card8, host), ks[0], new byte[8]);
          p("scp02."+tag+".card_cryptogram", cc); p("scp02."+tag+".host_cryptogram", hc);
          byte[] m1 = mac_des_3des(ks[1], cat(H.parseHex("8482010010"), hc), new byte[8]); p("scp02."+tag+".cmac_ext_auth", m1);
          byte[] icv = des_ecb(m1, ks[1]); p("scp02."+tag+".icv1", icv);
          byte[] m2 = mac_des_3des(ks[1], H.parseHex("84F240020A4F00"), icv); p("scp02."+tag+".cmac_get_status", m2);
          byte[] icv2 = des_ecb(m2, ks[1]); byte[] data = H.parseHex("C4021388DECAFFC00201B00B5111CB"); byte[] m3 = mac_des_3des(ks[1], cat(new byte[]{(byte)0x84,(byte)0xE8,(byte)0x00,(byte)0x00,(byte)(data.length+8)}, data), icv2); p("scp02."+tag+".cmac_load", m3);
        }
        System.out.println("# SCP03");
        byte[] aenc = H.parseHex("000102030405060708090A0B0C0D0E0F"), amac = H.parseHex("101112131415161718191A1B1C1D1E1F"), armac = H.parseHex("202122232425262728292A2B2C2D2E2F");
        byte[] ctx = cat(host, card);
        byte[] senc = scp03_kdf(aenc, (byte)0x04, ctx, 128), smac = scp03_kdf(amac, (byte)0x06, ctx, 128), srmac = scp03_kdf(armac, (byte)0x07, ctx, 128);
        p("scp03.s_enc", senc); p("scp03.s_mac", smac); p("scp03.s_rmac", srmac);
        p("scp03.card_cryptogram", scp03_kdf(smac, (byte)0x00, ctx, 64)); byte[] hc = scp03_kdf(smac, (byte)0x01, ctx, 64); p("scp03.host_cryptogram", hc);
        byte[] c1 = aes_cmac(smac, cat(new byte[16], H.parseHex("8482010010"), hc), 128); p("scp03.cmac_ext_auth16", c1); p("scp03.cmac_ext_auth", java.util.Arrays.copyOf(c1, 8));
        byte[] c2 = aes_cmac(smac, cat(c1, H.parseHex("84F240020A4F00")), 128); p("scp03.cmac_get_status16", c2);
                Cipher aes = Cipher.getInstance("AES/ECB/NoPadding"); aes.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(senc, "AES")); byte[] ctr = new byte[16]; ctr[15] = 1; p("scp03.icv_enc_1", aes.doFinal(ctr)); ctr[0] = (byte)0x80; p("scp03.icv_resp_1", aes.doFinal(ctr));
        p("scp03.cmac_c9_00", aes_cmac(smac, cat(c2, new byte[]{(byte)0x84,(byte)0xE6,(byte)0x0C,(byte)0x00,(byte)(7+8)}, H.parseHex("C900")), 128));
        System.out.println("# AES-CMAC RFC4493 + NIST");
        byte[] k = H.parseHex("2B7E151628AED2A6ABF7158809CF4F3C");
        p("cmac.rfc4493.empty", aes_cmac(k, new byte[0], 128)); p("cmac.rfc4493.msg16", aes_cmac(k, H.parseHex("6BC1BEE22E409F96E93D7E117393172A"), 128)); p("cmac.rfc4493.msg40", aes_cmac(k, H.parseHex("6BC1BEE22E409F96E93D7E117393172AAE2D8A571E03AC9C9EB76FAC45AF8E5130C81C46A35CE411"), 128)); p("cmac.rfc4493.msg64", aes_cmac(k, H.parseHex("6BC1BEE22E409F96E93D7E117393172AAE2D8A571E03AC9C9EB76FAC45AF8E5130C81C46A35CE411E5FBC1191A0A52EFF69F2445DF4F9B17AD2B417BE66C3710"), 128));
        System.out.println("# DES");
        Cipher d = Cipher.getInstance("DES/ECB/NoPadding"); d.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(H.parseHex("133457799BBCDFF1"), "DES")); p("des.fips81.k1p1", d.doFinal(H.parseHex("0123456789ABCDEF")));
        d.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(H.parseHex("0E329232EA6D0D73"), "DES")); p("des.fips81.k2p2", d.doFinal(H.parseHex("1122334455667788")));
        Cipher t = Cipher.getInstance("DESede/ECB/NoPadding"); t.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(H.parseHex("0123456789ABCDEF23456789ABCDEF01456789ABCDEF0123"), "DESede")); p("3des.kat.q", t.doFinal(H.parseHex("5468652071756665"))); p("3des.kat.brown", t.doFinal(H.parseHex("2062726F776E2066"))); p("3des.kat.jump", t.doFinal(H.parseHex("6A756D706564206F")));
        Cipher single = Cipher.getInstance("DES/ECB/NoPadding"); single.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(H.parseHex("0123456789ABCDEF"), "DES")); p("3des.ede_equals_des", t.doFinal(single.doFinal(single.doFinal(H.parseHex("1122334455667788")))));
    }
}

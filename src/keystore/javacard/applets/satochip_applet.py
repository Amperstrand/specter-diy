"""
Satochip applet for Satochip hardware wallet communication.
Inherits from SecureAppletBase for secure channel functionality.
"""
from .secure_applet_base import SecureAppletBase
from .applet import ISOException, AppletException, CardStateError
from binascii import hexlify


class SatochipApplet(SecureAppletBase):
    """Applet for communicating with Satochip cards.
    
    Inherits secure channel functionality from SecureAppletBase.
    """

    # Satochip AID (Application Identifier) - ASCII "SatoChip"
    AID = bytes([0x53, 0x61, 0x74, 0x6F, 0x43, 0x68, 0x69, 0x70])
    NAME = "Satochip"

    # CLA byte for Satochip commands
    CLA = 0xB0

    # Instruction bytes
    INS_VERIFY_PIN = 0x42
    INS_GET_STATUS = 0x3C
    INS_BIP32_GET_AUTHENTIKEY = 0x73
    INS_BIP32_GET_EXTENDED_KEY = 0x6D
    INS_SIGN_TRANSACTION_HASH = 0x7A  # Direct hash signing; 0x6F/0x6E are removed in applet v0.16 (SW_INS_DEPRECATED 0x9C26)
    INS_FACTORY_RESET = 0xFD  # applet v0.16+: single APDU, P1=0xAA P2=0x55, secure channel, no PIN

    def __init__(self, connection):
        """Initialize with card connection."""
        super().__init__(connection, self.AID)
        self.protocol_version = None
        self.card_status = None
        print("[Satochip] Applet initialized")

    def detect_protocol_version(self):
        """Plaintext GET_STATUS (INS 0x3C) probe -> (major, minor).

        Wire truth (Toporin SatochipApplet tags v0.14-0.1, v0.14-0.2,
        v0.16-0.1 read 2026-11-15): v0.14 and v0.16 share the SAME secure
        channel (INS 0x81/0x82, HMAC-SHA160 sc_key/sc_mac KDF, odd-IV
        counter, PKCS#7) — there is NO channel split between protocol
        generations. What differs is command surface (0x6F/0x6E removed
        in v0.16; factory reset 0xFD is v0.16-only; UnblockPIN format).
        Version-gate those, never the channel.
        """
        resp_data, sw1, sw2 = self.get_card_status()
        if (sw1, sw2) != (0x90, 0x00):
            from .applet import ISOException
            raise ISOException("{:02x}{:02x}".format(sw1, sw2))
        self.card_status = self.parse_status(bytes(resp_data))
        if "protocol_major_version" not in self.card_status:
            print("[Satochip] GET_STATUS too short for a version — "
                  "version gating disabled")
            return None
        self.protocol_version = (
            self.card_status["protocol_major_version"],
            self.card_status["protocol_minor_version"],
        )
        print("[Satochip] card protocol %d.%02d" % self.protocol_version)
        return self.protocol_version

    def init_secure_channel(self):
        self.detect_protocol_version()
        super().init_secure_channel()

    def factory_reset(self):
        """Reset the card to factory defaults (INS 0xFD, applet v0.16+).

        Single APDU P1=0xAA P2=0x55 over the secure channel, PIN not
        required. Requires applet protocol 0.16; v0.14 cards answer
        6D00 (INS unknown) — the v0.14 reset path is PIN+PUK exhaustion.
        """
        if self.protocol_version is None:
            self.detect_protocol_version()
        if self.protocol_version is not None and self.protocol_version < (0, 16):
            raise AppletException(
                "factory_reset requires applet protocol 0.16; card is "
                "%d.%02d (v0.14 reset = PIN+PUK exhaustion)"
                % self.protocol_version)
        apdu = bytes([self.CLA, self.INS_FACTORY_RESET, 0xAA, 0x55])
        print("[Satochip] TX (encrypted): FACTORY_RESET")
        self.secure_request(apdu)
        print("[Satochip] Factory reset complete")

    def get_card_status(self):
        """Get card status without secure channel (INS 0x3C)."""
        apdu = bytes([self.CLA, self.INS_GET_STATUS, 0x00, 0x00])
        data = self.conn.transmit(apdu)
        resp_data, sw1, sw2 = data[0], data[1], data[2]
        print("[Satochip] GET_STATUS response:", len(resp_data), "bytes")
        return resp_data, sw1, sw2

    def parse_status(self, resp_data):
        """Parse GET_STATUS response into dict."""
        if len(resp_data) < 8:
            return {}
        status = {
            'protocol_major_version': resp_data[0],
            'protocol_minor_version': resp_data[1],
            'applet_major_version': resp_data[2],
            'applet_minor_version': resp_data[3],
            'PIN0_remaining_tries': resp_data[4],
            'PUK0_remaining_tries': resp_data[5],
            'PIN1_remaining_tries': resp_data[6],
            'PUK1_remaining_tries': resp_data[7],
        }
        if len(resp_data) >= 10:
            status['is_seeded'] = resp_data[9] != 0x00
        if len(resp_data) >= 11:
            status['setup_done'] = resp_data[10] != 0x00
        if len(resp_data) >= 12:
            status['needs_secure_channel'] = resp_data[11] != 0x00
        print("[Satochip] Parsed status:", status)
        return status

    def verify_pin(self, pin):
        """Verify PIN to unlock the card."""
        if isinstance(pin, str):
            pin = pin.encode()

        inner_apdu = bytes([self.CLA, self.INS_VERIFY_PIN, 0x00, 0x00, len(pin)]) + pin
        print("[Satochip] TX (encrypted): VERIFY_PIN")

        self.secure_request(inner_apdu)
        print("[Satochip] PIN verified successfully")
        return (True, None)

    def get_authentikey(self):
        """Get authentikey — recovered from self-signature (fp#3).

        Returns: 33-byte compressed pubkey (device identity).
        """
        apdu = bytes([self.CLA, self.INS_BIP32_GET_AUTHENTIKEY, 0x00, 0x00])
        print("[Satochip] TX (encrypted): GET_AUTHENTIKEY")

        resp = self.secure_request(apdu)
        print("[Satochip] Authentikey received:", len(resp), "bytes")
        from .seedkeeper_securechannel import parse_xpub_response
        pubkey, _ = parse_xpub_response(resp)
        return pubkey

    def get_extended_key(self, path, for_signing=False):
        """Get extended key (pubkey + chaincode) at derivation path (INS 0x6D).

        Args:
            path: Derivation path as bytes (4 bytes per level, big-endian)
            for_signing: If True, use P2=0x00 (full private-key derivation).
                P2=0x40 stores a watch-only key on the card — signing with
                keynbr=0xFF after a P2=0x40 derivation produces an
                unverifiable signature (proven on hardware 2026-11-04).
                Always derive with for_signing=True before sign_transaction_hash(0xFF, ...).

        Returns:
            tuple: (pubkey_bytes, chaincode_bytes)
        """
        from ..util import path_to_bytes

        if isinstance(path, str):
            path = path_to_bytes(path)

        depth = len(path) // 4
        p2 = 0x00 if for_signing else 0x40

        apdu = bytes([self.CLA, self.INS_BIP32_GET_EXTENDED_KEY, depth, p2, len(path)]) + path
        print("[Satochip] TX (encrypted): GET_EXTENDED_KEY depth=", depth)

        try:
            resp = self.secure_request(apdu)
        except CardStateError as e:
            # 9c01 = key cache full -> retry with the no-cache bit (0x80),
            # pysatochip CardConnector.py:1272-1280 behavior
            if not str(e.args[0]).startswith("9c01"):
                raise
            apdu = bytes([self.CLA, self.INS_BIP32_GET_EXTENDED_KEY,
                          depth, p2 | 0x80, len(path)]) + path
            print("[Satochip] key cache full — retrying with P2 no-cache bit")
            resp = self.secure_request(apdu)
        print("[Satochip] Extended key response:", len(resp), "bytes")

        if len(resp) < 66:
            raise AppletException("Invalid extended key response: %d bytes" % len(resp))

        chaincode = bytes(resp[0:32])
        # recover the pubkey from the self-signature (not a blind 0x02 prefix);
        # the 0x6D self-sig covers chaincode || 0x0020 || coordx
        from .seedkeeper_securechannel import parse_xpub_response
        pubkey, _ = parse_xpub_response(resp[32:], msg_prefix=chaincode)

        print("[Satochip] Chaincode:", hexlify(chaincode))
        print("[Satochip] Pubkey (recovered):", hexlify(pubkey))

        return (pubkey, chaincode)
    
    def _path_to_bytes(self, path_str):
        """Convert derivation path string to bytes - DEPRECATED, uses util.path_to_bytes."""
        from ..util import path_to_bytes
        return path_to_bytes(path_str)
    
    def sign_transaction_hash(self, keynbr, tx_hash):
        """Sign a transaction hash directly (INS 0x7A).
        
        This is simpler than INS 0x6F which requires full transaction parsing.
        
        Args:
            keynbr: Key number (0xFF for BIP32 derived key from current path)
            tx_hash: 32-byte transaction hash to sign
        
        Returns:
            bytes: DER-encoded signature (typically 70-72 bytes)
        """
        if len(tx_hash) != 32:
            raise AppletException("Invalid tx_hash length: %d, expected 32" % len(tx_hash))
        
        # APDU: CLA INS P1 P2 Lc [tx_hash]
        # P1 = keynbr (0xFF for BIP32)
        # P2 = 0x00
        # No 2FA (chalresponse=None) for basic signing
        apdu = bytes([self.CLA, self.INS_SIGN_TRANSACTION_HASH, keynbr, 0x00, len(tx_hash)]) + tx_hash
        print("[Satochip] TX (encrypted): SIGN_TRANSACTION_HASH")
        
        resp = self.secure_request(apdu)
        print("[Satochip] Signature response:", len(resp), "bytes")
        
        # Response is DER-encoded signature
        return resp
    
    def get_xpub(self, path_str, xtype='p2wpkh', is_mainnet=True):
        """Get full xpub at derivation path.
        
        This method constructs the full xpub including depth, fingerprint, 
        child_number, chaincode, and pubkey - matching the format expected
        by specter-diy wallet code.
        
        Args:
            path_str: Derivation path like "m/44h/0h/0h"
            xtype: Extended key type ('standard', 'p2wpkh-p2sh', 'p2wpkh', etc.)
            is_mainnet: True for mainnet, False for testnet
        
        Returns:
            HDKey: Extended public key object
        """
        from embit import bip32
        
        # Convert path to bytes using utility function
        from ..util import path_to_bytes, derive_fingerprint
        path_bytes = path_to_bytes(path_str)
        depth = len(path_bytes) // 4
        
        # Get extended key from card
        pubkey, chaincode = self.get_extended_key(path_bytes)
        
        if depth == 0:
            # Master key - fingerprint is 0x00000000, child_number is 0x00000000
            parent_fingerprint = b'\x00\x00\x00\x00'
            child_number = b'\x00\x00\x00\x00'
        else:
            # Get parent key for fingerprint
            parent_path = path_bytes[:-4]  # Remove last 4 bytes
            parent_pubkey, _ = self.get_extended_key(parent_path)
            # Use shared utility for fingerprint derivation
            parent_fingerprint = derive_fingerprint(parent_pubkey)
            # Child number = last 4 bytes of path
            child_number = path_bytes[-4:]
        
        # Build xpub - we need to construct the full 78-byte extended key
        # Format: version(4) | depth(1) | fingerprint(4) | child_number(4) | chaincode(32) | pubkey(33)
        
        # Version bytes based on xtype and network
        XPUB_VERSIONS = {
            'standard': (b'\x04\x88\xb2\x1e', b'\x04\x35\x87\xcf'),      # xpub, tpub
            'p2wpkh-p2sh': (b'\x04\x9d\x7c\xb2', b'\x04\x4a\x52\x66'),  # ypub, upub
            'p2wpkh': (b'\x04\xb2\x47\x46', b'\x04\x5f\x1c\xf6'),        # zpub, vpub
            'p2wsh-p2sh': (b'\x02\x95\xb4\x3f', b'\x02\x42\x89\xef'),    # Ypub, Upub
            'p2wsh': (b'\x02\xaa\x7e\xd3', b'\x02\x57\x54\x83'),        # Zpub, Vpub
        }
        
        version = XPUB_VERSIONS.get(xtype, XPUB_VERSIONS['p2wpkh'])
        version = version[0] if is_mainnet else version[1]
        
        # Construct extended key data
        xpub_data = version + bytes([depth]) + parent_fingerprint + child_number + chaincode + pubkey
        
        print("[Satochip] XPUB data (78 bytes):", hexlify(xpub_data))
        
        # Parse as HDKey using read_from with BytesIO
        from io import BytesIO
        stream = BytesIO(xpub_data)
        xpub = bip32.HDKey.read_from(stream)
        
        return xpub

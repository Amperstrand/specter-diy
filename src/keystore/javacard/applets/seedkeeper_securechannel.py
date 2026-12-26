"""
SeedKeeper Secure Channel Applet - Crypto Primitives

Implements HMAC-SHA1 and PKCS#7 padding for JavaCard secure channel.

RFC 2104: HMAC = H(K XOR opad || H(K XOR ipad || text))
"""

import hashlib
import secp256k1
try:
    from ucryptolib import aes
except ImportError:
    # ucryptolib requires MICROPY_PY_USSL which is 0 on this build;
    # the scard usermod's AES or a future hardware-AES binding covers this.
    # The secure channel is only used when a Satochip card is actually
    # detected at runtime, so a missing AES module at import time is
    # non-fatal — it fails loudly when channel operations are attempted.
    aes = None
from rng import get_random_bytes


# Constants
AES_BLOCK = 16
IV_SIZE = 16
MAC_SIZE = 20
AES_CBC = 2


class SecureChannelError(Exception):
    """A card response that does not match the secure channel's envelope."""

    pass


def recover_pubkey_from_sig(coordx, sig_der, msg_prefix=b''):
    """Recover the full compressed pubkey from an x-only coord + self-signature.

    Signed message framing differs by INS (source-read from the v0.14-0.2
    applet, 2026-11-15): INS 0x81 (secure channel) and INS 0x73
    (authentikey) sign sha256(0x0020 || coordx); INS 0x6D (extended key)
    signs sha256(chaincode || 0x0020 || coordx) — pass the 32-byte
    chaincode as msg_prefix there. The earlier "responses have no
    self-signature / fallback to even-Y" note was a misdiagnosis of this
    framing difference (proven by exact recovery in the Rust client).

    Returns None if recovery fails (caller falls back to even-Y).
    """
    import hashlib
    msg = bytes(msg_prefix) + (len(coordx)).to_bytes(2, 'big') + bytes(coordx)
    h = hashlib.sha256(msg).digest()
    try:
        sig = secp256k1.ecdsa_signature_parse_der(bytes(sig_der))
    except Exception:
        return None
    for prefix in (b'\x02', b'\x03'):
        try:
            pub_parsed = secp256k1.ec_pubkey_parse(prefix + bytes(coordx))
            pub_ser = secp256k1.ec_pubkey_serialize(pub_parsed, secp256k1.EC_UNCOMPRESSED)
            if secp256k1.ecdsa_verify(sig, h, pub_ser[1:]):
                return prefix + bytes(coordx)
        except Exception:
            # wrong-parity candidate raises BadSignatureError — keep trying
            continue
    return None


def parse_xpub_response(resp, msg_prefix=b''):
    """Parse a coordx response, recovering the full pubkey when a sig is present.

    msg_prefix: INS 0x6D self-sigs cover sha256(chaincode || 0x0020 ||
    coordx) — pass the 32-byte chaincode there; no prefix for 0x81/0x73.
    Format WITH sig: [coordx_size(2) | coordx(N) | sig_size(2) | sig(N)]
    Format WITHOUT sig: [coordx_size(2) | coordx(N)]
    Returns: (compressed_pubkey_33B, remaining_bytes)
    """
    if len(resp) < 4:
        raise ValueError("response too short for coordx")
    coordx_size = (resp[0] << 8) | resp[1]
    if len(resp) < 2 + coordx_size:
        raise ValueError("response truncated before coordx")
    coordx = bytes(resp[2:2 + coordx_size])
    sig_off = 2 + coordx_size
    if len(resp) >= sig_off + 2:
        sig_size = (resp[sig_off] << 8) | resp[sig_off + 1]
        if sig_size > 0 and len(resp) >= sig_off + 2 + sig_size:
            sig = bytes(resp[sig_off + 2:sig_off + 2 + sig_size])
            pub = recover_pubkey_from_sig(coordx, sig, msg_prefix)
            if pub is not None:
                return pub, resp[sig_off + 2 + sig_size:]
    # fallback: no sig (v0.14 0x6D) or recovery failed — use even-Y
    return b'\x02' + coordx, resp[sig_off:] if len(resp) > sig_off else b''



def hmac_sha1(key: bytes, msg: bytes) -> bytes:
    """
    Compute HMAC-SHA1 as per RFC 2104.

    Args:
        key: The secret key (bytes)
        msg: The message to authenticate (bytes)

    Returns:
        20-byte HMAC-SHA1 digest

    RFC 2104: HMAC = H((K' ⊕ opad) || H((K' ⊕ ipad) || m))
    """
    # Block size for SHA-1 is 64 bytes
    BLOCK_SIZE = 64

    # Transform key if necessary
    if len(key) > BLOCK_SIZE:
        key = hashlib.sha1(key).digest()
    elif len(key) < BLOCK_SIZE:
        key = key + b'\x00' * (BLOCK_SIZE - len(key))
    # Inner and outer pads
    ipad = b'\x36' * BLOCK_SIZE
    opad = b'\x5c' * BLOCK_SIZE

    # Inner hash: H(K XOR ipad || msg)
    # XOR key with ipad and opad
    key_ipad = bytes(a ^ b for a, b in zip(key, ipad))
    key_opad = bytes(a ^ b for a, b in zip(key, opad))

    # Inner hash: H((K XOR ipad) || msg)
    inner_hash = hashlib.sha1(key_ipad + msg).digest()

    # Outer hash: H((K XOR opad) || inner_hash)
    return hashlib.sha1(key_opad + inner_hash).digest()


def pkcs7_pad(data: bytes, block_size: int = 16) -> bytes:
    """
    PKCS#7 pad data to a multiple of block_size.

    Args:
        data: Input data to pad (bytes)
        block_size: Block size in bytes (default 16 for AES)

    Returns:
        Padded data

    Algorithm: pad_len = block_size - (len(data) % block_size)
              return data + bytes([pad_len] * pad_len)
    """
    pad_len = block_size - (len(data) % block_size)
    return data + bytes([pad_len] * pad_len)


def pkcs7_unpad(data: bytes) -> bytes:
    """
    Remove PKCS#7 padding from data.

    Args:
        data: Padded data (bytes)

    Returns:
        Unpadded data

    Raises:
        ValueError: If padding is invalid
    """
    # Last byte is padding length
    padding_len = data[-1]

    # Validate padding (all bytes must equal padding_len)
    if padding_len == 0:
        raise ValueError("Invalid PKCS#7 padding: padding length is 0")

    # Check all padding bytes
    for i in range(1, padding_len + 1):
        if data[-i] != padding_len:
            raise ValueError("Invalid PKCS#7 padding: expected {}, got {}".format(padding_len, data[-i]))

    return data[:-padding_len]


class SeedKeeperSecureChannel:
    """
    Secure channel implementation for SeedKeeper JavaCard applet.
    
    Implements ECDH key exchange with AES-CBC encryption and HMAC-SHA1 authentication.
    """
    
    def __init__(self):
        """Initialize secure channel state."""
        self.aes_key = None
        self.mac_key = None
        self.iv_counter = 1
        self.is_initialized = False

    def initiate(self, connection, cla=0xB0):
        """
        Perform ECDH key exchange via INS 0x81.
        
        Args:
            connection: Card connection object with transmit() method
            cla: Class byte (default 0xB0)
        
        Returns:
            None (keys are stored in instance attributes)
        
        Note: Does NOT verify card's ECDSA signatures (MVP simplification).
        """
        # 1. Generate ephemeral keypair
        secret = get_random_bytes(32)
        pubkey = secp256k1.ec_pubkey_create(secret)
        pub_bytes = secp256k1.ec_pubkey_serialize(pubkey, secp256k1.EC_UNCOMPRESSED)  # 65 bytes
        
        # 2. Send INIT_SC APDU (INS 0x81)
        apdu = bytes([cla, 0x81, 0x00, 0x00, 0x41]) + pub_bytes
        data = connection.transmit(apdu)
        resp_data = data[0]  # bytes object
        sw1, sw2 = data[1], data[2]
        if sw1 != 0x90 or sw2 != 0x00:
            raise ValueError('INIT_SC failed: SW={:02X}{:02X}'.format(sw1, sw2))
        coordx_size = (resp_data[0] << 8) | resp_data[1]
        coordx = bytes(resp_data[2:2+coordx_size])

        # try signature recovery, for the correct Y parity
        sig_size_off = 2 + coordx_size
        recovered = None
        if len(resp_data) >= sig_size_off + 2:
            sig_size = (resp_data[sig_size_off] << 8) | resp_data[sig_size_off + 1]
            if sig_size > 0:
                sig = bytes(resp_data[sig_size_off + 2:sig_size_off + 2 + sig_size])
                recovered = recover_pubkey_from_sig(coordx, sig)

        card_pubkey_compressed = recovered or (b'\x02' + coordx)
        card_pubkey = secp256k1.ec_pubkey_parse(card_pubkey_compressed)
        
        # 5. Compute ECDH shared secret: tweak_mul(card_pubkey, our_secret)
        # Note: ec_pubkey_tweak_mul modifies in place and returns None, so we need to copy first
        # Copy the pubkey by serializing and re-parsing (see securechannel.py for pattern)
        shared_point = secp256k1.ec_pubkey_parse(
            secp256k1.ec_pubkey_serialize(card_pubkey)
        )
        secp256k1.ec_pubkey_tweak_mul(shared_point, secret)  # Modifies in place
        shared_bytes = secp256k1.ec_pubkey_serialize(shared_point, secp256k1.EC_UNCOMPRESSED)
        shared_secret = shared_bytes[1:33]  # X-coordinate only (skip 0x04 prefix)
        
        # 6. Derive keys using HMAC-SHA1
        self.aes_key = hmac_sha1(shared_secret, b'sc_key')[:16]
        self.mac_key = hmac_sha1(shared_secret, b'sc_mac')
        self.is_initialized = True

    def encrypt_apdu(self, inner_apdu: bytes, cla=0xB0) -> bytes:
        """
        Encrypt APDU for secure channel (INS 0x82).
        
        Args:
            inner_apdu: The plaintext APDU to encrypt
            cla: Class byte (default 0xB0)
        
        Returns:
            Wrapped encrypted APDU ready for transmission
        
        Raises:
            ValueError: If secure channel not initialized
        """
        if not self.is_initialized:
            raise ValueError("Secure channel not initialized")
        
        # 1. Generate IV: 12 random + 4-byte counter (big-endian)
        iv = get_random_bytes(12) + self.iv_counter.to_bytes(4, 'big')
        
        # 2. Ensure IV last byte is ODD (required by SeedKeeper protocol)
        if iv[15] % 2 == 0:
            iv = iv[:15] + bytes([iv[15] | 0x01])
        
        # 3. Pad and encrypt with AES-CBC
        padded = pkcs7_pad(inner_apdu, AES_BLOCK)
        cipher = aes(self.aes_key, AES_CBC, iv)
        ciphertext = cipher.encrypt(padded)
        
        # 4. Compute MAC: HMAC(iv || len(ct) || ct)
        mac_data = iv + len(ciphertext).to_bytes(2, 'big') + ciphertext
        mac = hmac_sha1(self.mac_key, mac_data)
        
        # 5. Build payload: iv + len(ct)(2) + ct + len(mac)(2) + mac
        payload = iv + len(ciphertext).to_bytes(2, 'big') + ciphertext + (20).to_bytes(2, 'big') + mac
        
        # 6. Wrap as INS 0x82 APDU
        wrapped = bytes([cla, 0x82, 0x00, 0x00, len(payload)]) + payload
        
        # 7. Increment counter by 2 (SeedKeeper protocol requirement)
        self.iv_counter += 2
        
        return wrapped

    def decrypt_response(self, encrypted_response: bytes) -> bytes:
        """
        Decrypt a card response envelope: IV(16) + data_size(2) + ciphertext.

        The card's response carries no MAC, only the request does, so there
        is nothing to verify. The envelope is rejected instead unless it
        matches the wire format exactly (issue #52).
        
        Args:
            encrypted_response: Raw encrypted response from card
        
        Returns:
            Decrypted plaintext response
        
        Raises:
            SecureChannelError: If the envelope is malformed
        """
        try:
            # 1. Parse: IV(16) + data_size(2) + ciphertext, nothing more
            if len(encrypted_response) < 18:
                raise ValueError(
                    "response shorter than the IV(16)+size(2) header")
            card_iv = encrypted_response[:16]
            data_size = int.from_bytes(encrypted_response[16:18], 'big')
            if data_size == 0 or (data_size % AES_BLOCK) != 0:
                raise ValueError(
                    "ciphertext size %d is not a positive multiple of %d"
                    % (data_size, AES_BLOCK))
            if len(encrypted_response) != 18 + data_size:
                raise ValueError(
                    "envelope length %d does not match declared ciphertext "
                    "size %d" % (len(encrypted_response), data_size))
            ciphertext = encrypted_response[18:]

            # 2. Decrypt with AES-CBC
            cipher = aes(self.aes_key, AES_CBC, card_iv)
            plaintext = cipher.decrypt(ciphertext)

            # 3. Unpad and return
            return pkcs7_unpad(plaintext)
        except (ValueError, IndexError) as e:
            raise SecureChannelError("malformed card response: %s" % e)


"""The firmware's SCP02 against the reference's own bytes.

GlobalPlatformPro's session with a GlobalPlatform card manager was recorded
from the wire (tests_native/gp_reference.py). Every command the firmware's
code sends for that session must be the reference's command, byte for byte:
INITIALIZE UPDATE, EXTERNAL AUTHENTICATE and the chained GET STATUS MACs.

This is what the known-answer tests could not catch. The oracle and the code
under test were written from one reading of the protocol, and both read the
card challenge as the 6 bytes after the sequence counter where the reference
reads all 8: the vectors agreed with the code, and both were wrong.
"""
import unittest

from tests_native import gp_reference, gp_support

HAVE_AES = gp_support.install_real_aes()

from keystore.javacard.gp import registry, scp02  # noqa: E402


class RecordedCard(object):
    """Answers what the recorded card answered, in order, and remembers
    every command."""

    def __init__(self, answers):
        self.answers = [[answer, 0x90, 0x00] for answer in answers]
        self.commands = []

    def transmit(self, apdu):
        self.commands.append(bytes(apdu))
        return self.answers.pop(0)


@unittest.skipUnless(HAVE_AES, "ucryptolib has no real AES here")
class ReferenceSessionTests(unittest.TestCase):
    KEYS = {"enc": gp_reference.ENC, "mac": gp_reference.MAC}

    def open(self):
        card = RecordedCard([b""])
        session = scp02.SCP02Session(self.KEYS, gp_reference.HOST_CHALLENGE)
        self.assertEqual(scp02.build_initialize_update(0x00, gp_reference.HOST_CHALLENGE),
                         gp_reference.INITIALIZE_UPDATE)
        parsed = scp02.parse_initialize_update(gp_reference.INITIALIZE_UPDATE_RESPONSE)
        # start() refuses a card whose cryptogram does not verify
        host_cryptogram = session.start(parsed)
        session.external_authenticate(card, host_cryptogram)
        return session, card

    def test_initialize_update_and_external_authenticate(self):
        _, card = self.open()
        self.assertEqual(card.commands, [gp_reference.EXTERNAL_AUTHENTICATE])

    def test_chained_get_status(self):
        session, card = self.open()
        self.assertEqual([p1 for p1, _, _ in gp_reference.GET_STATUS], [0x80, 0x40, 0x10, 0x20])
        for p1, command, answer in gp_reference.GET_STATUS:
            card.answers.append([answer, 0x90, 0x00])
            data = registry.get_status(session, card, p1)
            self.assertEqual(card.commands[-1], command, "GET STATUS %02X" % p1)
            self.assertTrue(registry.parse_response(data))

    def test_the_six_bytes_after_the_counter_do_not_verify(self):
        # The reading the code had before this test: the challenge without
        # its sequence counter. The reference's card did not compute that.
        parsed = scp02.parse_initialize_update(gp_reference.INITIALIZE_UPDATE_RESPONSE)
        self.assertEqual(parsed["sequence_counter"] + parsed["card_challenge"][2:], parsed["card_challenge"])
        self.assertEqual(len(parsed["card_challenge"]), 8)
        s_enc = scp02.derive_session_key(gp_reference.ENC, scp02.CONST_ENC, parsed["sequence_counter"])
        six = parsed["card_challenge"][2:]
        self.assertNotEqual(scp02.card_cryptogram(s_enc, gp_reference.HOST_CHALLENGE, six),
                            parsed["card_cryptogram"])


if __name__ == "__main__":
    unittest.main()

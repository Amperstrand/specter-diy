"""No print statement may write seed material to the console.

A static check over ``src/``. A ``print(`` whose argument is one of the
wallet's secret variables — the BIP39 entropy, a mnemonic, the encrypted
secret, a PIN, a passphrase — fails this test, whether it is printed bare or
dumped in hex. Counts, lengths and status words are not secrets and pass.

Run against one file from the shell::

    git show <rev>:<path> | python3 test/tests_native/test_secret_prints.py
"""
import os
import re
import sys
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"

# entropy, mnemonic, enc_secret: bare or hex-dumped.
# pin, passphrase: only when named as a whole word (``pin_attempts`` is a count).
SECRET = r"(entropy|mnemonic|enc_secret|pin|passphrase)"
DUMP = re.compile(
    r"print\(.*(?:hexlify\(%s\b|\bfor\s+\w+\s+in\s+%s\b|[(,\s]%s\s*[,)])"
    % (SECRET, SECRET, SECRET)
)


def secret_prints(lines):
    """Yield (line number, line) for every print that writes a secret variable."""
    for number, line in enumerate(lines, 1):
        if "print(" in line and DUMP.search(line):
            yield number, line.rstrip()


def secret_prints_in_tree(root):
    for directory, _, files in sorted(os.walk(root)):
        for name in sorted(files):
            if name.endswith(".py"):
                path = Path(directory) / name
                for number, line in secret_prints(path.read_text().splitlines()):
                    yield "%s:%d" % (path.relative_to(ROOT), number), line


class SecretPrintsTest(TestCase):
    def test_no_print_writes_a_secret(self):
        offenders = ["%s  %s" % hit for hit in secret_prints_in_tree(SRC)]
        self.assertEqual(
            [],
            offenders,
            "seed material or a PIN is printed in src/:\n" + "\n".join(offenders),
        )

    def test_the_check_catches_a_hex_dump(self):
        # The two lines this check was written for (seedkeeper_applet.py,
        # removed 2026-12-24), and a bare print.
        bad = [
            "                print(\"[SeedKeeper] Entropy (hex):\", ''.join('{:02x}'.format(b) for b in entropy))",
            "            print(hexlify(mnemonic))",
            "        print('PIN:', pin)",
        ]
        self.assertEqual(3, len(list(secret_prints(bad))))

    def test_the_check_passes_counts_and_names(self):
        fine = [
            '                    print("[SeedKeeper] Mnemonic length:", mnemonic_len)',
            '                print("[SeedKeeper] MASTERSEED: masterseed_size=", masterseed_size,',
            '                      "wordlist=", wordlist, "entropy_size=", entropy_size)',
            "        print('[Satochip] PIN attempts remaining:', pin_attempts)",
            '        print("[Satochip] TX (encrypted): VERIFY_PIN")',
        ]
        self.assertEqual([], list(secret_prints(fine)))


if __name__ == "__main__":
    hits = list(secret_prints(sys.stdin.read().splitlines()))
    for number, line in hits:
        print("%d: %s" % (number, line))
    sys.exit(1 if hits else 0)

"""The attempt counter: how many authentications each card has cost.

On this card family an INITIALIZE UPDATE with the wrong keys burns a
try that nobody can give back. So the count is kept per card, in
flash, and it is written before the command goes out: a crash between
the write and the answer still counts as a spent attempt.

A store that cannot be read or written raises: no count, no attempt.
"""

import os
from .errors import BudgetExhausted, DataError

DEFAULT_CAP = 1


class MemoryAttemptStore:
    """Counter for tests and for a host that runs once."""

    def __init__(self):
        self._count = {}

    def attempts(self, key):
        return self._count.get(key, 0)

    def consume(self, key, cap=DEFAULT_CAP):
        """Take one attempt for key. Returns the new count. Raises
        BudgetExhausted and changes nothing when the cap is reached."""
        if cap < 1:
            raise BudgetExhausted("attempt cap for this card is %d" % cap)
        n = self.attempts(key)
        if n >= cap:
            raise BudgetExhausted("%d of %d authentication attempts for this card are used up"
                                  % (n, cap))
        self._count[key] = n + 1
        return n + 1

    def reset(self, key):
        """Owner action only: hand the attempts back."""
        self._count.pop(key, None)


class FileAttemptStore(MemoryAttemptStore):
    """Lines of 'registry_key=count' in a text file, replaced by rename."""

    def __init__(self, path):
        MemoryAttemptStore.__init__(self)
        self.path = path
        self._load()

    def _load(self):
        self._count = {}
        try:
            with open(self.path, "rb") as f:
                data = f.read()
        except OSError:
            return  # no file yet: no attempt was ever made
        for line in data.split(b"\n"):
            line = line.strip()
            if not line:
                continue
            key, sep, value = line.partition(b"=")
            if not sep or not key or not value.isdigit():
                raise DataError("attempt file %s is malformed; refusing to count" % self.path)
            self._count[key.decode()] = int(value)

    def _save(self):
        lines = b"".join(b"%s=%d\n" % (k.encode(), v) for k, v in sorted(self._count.items()))
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "wb") as f:
                f.write(lines)
            os.rename(tmp, self.path)
        except OSError as e:
            raise DataError("attempt file %s could not be written: %s" % (self.path, str(e)))

    def consume(self, key, cap=DEFAULT_CAP):
        n = MemoryAttemptStore.consume(self, key, cap)
        self._save()
        return n

    def reset(self, key):
        MemoryAttemptStore.reset(self, key)
        self._save()

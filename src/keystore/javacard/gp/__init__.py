"""GlobalPlatform card management for the Specter firmware.

Lists, installs and deletes CAP applets on a JavaCard through its
card manager (the Issuer Security Domain), over SCP02 or SCP03.

Nothing in this package authenticates unless keystore.javacard.gp.manager
is asked to, explicitly, with keys the caller supplies at call time. No
key is stored here, no command is sent at import, and the zero-risk
identify step (SELECT + GET DATA CPLC) is the only thing that runs
without the gate in manager.py having passed.

Structure:
  errors.py     exceptions
  apdu.py       status words, transmit, TLV helpers
  des.py        DES / triple DES (pure Python)
  aes_cmac.py   AES-CMAC
  scp02.py      SCP02 session
  scp03.py      SCP03 session
  cplc.py       CPLC read and parse (card identity)
  registry.py   GET STATUS
  capfile.py    CAP load image validation
  loader.py     INSTALL [for load], LOAD, INSTALL [for install]
  deleter.py    DELETE
  budget.py     persistent per-card attempt counter
  manager.py    the explicit command path; the only place that opens a session
"""

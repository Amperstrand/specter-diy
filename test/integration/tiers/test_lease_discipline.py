"""The device tier's lease discipline, checked without a coordinator.

`labgrid-client` is replaced; nothing here touches the bench.
"""
import subprocess

import pytest

import conftest

ME = "specter-diy#240~est=6h~hil-campaign"
OTHER = "ccid#101~est=30m~t1-retry-probe"
HOST = "ai-legion-small"


def _who(*rows):
    """`labgrid-client who` output, as the bench coordinator prints it: one row
    per held place, the user and the host in their own columns. A free place
    has no row."""
    out = "User                                        Host             Place              Changed                   \n"
    for user, host, place in rows:
        out += f"{user:<44} {host:<16} {place:<18} 2026-12-25 15:05:30.872458\n"
    return out


def _ours(user, *others):
    return _who(*others, (user, HOST, conftest.DEVICE_PLACE))


class _Proc:
    returncode = 0
    stdout = ""
    stderr = ""


def test_holder_is_the_signed_identity(monkeypatch):
    cmds = []

    def fake_sh(cmd, timeout=90):
        cmds.append(cmd)
        return _ours(ME, ("root", "ai-legion", "android-emulator"))

    monkeypatch.setattr(conftest, "sh", fake_sh)
    assert conftest.bench_holder() == ME
    assert len(cmds) == 1 and " who " in cmds[0], "the holder is read from `who`"


def test_a_signed_identity_with_a_slash_is_one_user(monkeypatch):
    slash = "amperstrand-ops/x#1~est=30m~slash-in-project"
    monkeypatch.setattr(conftest, "sh", lambda cmd: _ours(slash))
    assert conftest.bench_holder() == slash


def test_free_place_has_no_holder(monkeypatch):
    monkeypatch.setattr(conftest, "sh", lambda cmd: _who())
    assert conftest.bench_holder() == ""
    monkeypatch.setattr(conftest, "sh",
                        lambda cmd: _who(("root", "ai-legion", "ws3915i-79b1")))
    assert conftest.bench_holder() == ""


@pytest.mark.parametrize("ident", ["", "root", "specter-diy", "specter-diy#240",
                                   "specter-diy#240~est=6h",
                                   "specter-diy#240~est=6h~two words"])
def test_unsigned_identity_fails_the_run(monkeypatch, ident):
    monkeypatch.setenv("LG_USERNAME", ident)
    with pytest.raises(pytest.fail.Exception, match="signed"):
        conftest.bench_identity()


def test_signed_identity_passes(monkeypatch):
    monkeypatch.setenv("LG_USERNAME", ME)
    assert conftest.bench_identity() == ME


def test_a_place_another_lane_holds_is_left_alone(monkeypatch):
    monkeypatch.setenv("LG_USERNAME", ME)
    monkeypatch.setattr(conftest, "sh", lambda cmd: _ours(OTHER))

    def no_acquire(*a, **kw):
        raise AssertionError("acquire must not be run against a held place")

    monkeypatch.setattr(conftest.subprocess, "run", no_acquire)
    with pytest.raises(pytest.fail.Exception, match="held by"):
        conftest.DeviceBench()


def test_a_free_place_is_acquired_and_released_by_the_tier(monkeypatch):
    monkeypatch.setenv("LG_USERNAME", ME)
    cmds = []

    def fake_sh(cmd, timeout=90):
        cmds.append(cmd)
        return _who()

    monkeypatch.setattr(conftest, "sh", fake_sh)
    monkeypatch.setattr(conftest.subprocess, "run", lambda *a, **kw: _Proc())
    bench = conftest.DeviceBench()
    assert bench._leased is True
    assert not any("release" in c for c in cmds), "released before running"
    bench.release()
    assert sum("release" in c for c in cmds) == 1, "not released exactly once"


def test_the_daemon_s_hold_is_kept(monkeypatch):
    monkeypatch.setenv("LG_USERNAME", ME)
    cmds = []

    def fake_sh(cmd, timeout=90):
        cmds.append(cmd)
        return _ours(ME)

    monkeypatch.setattr(conftest, "sh", fake_sh)

    def no_acquire(*a, **kw):
        raise AssertionError("the place is already ours")

    monkeypatch.setattr(conftest.subprocess, "run", no_acquire)
    bench = conftest.DeviceBench()
    bench.release()
    assert not any("release" in c for c in cmds), "released the daemon's hold"

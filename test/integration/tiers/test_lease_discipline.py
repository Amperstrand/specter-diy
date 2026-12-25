"""The device tier's lease discipline, checked without a coordinator.

`labgrid-client` is replaced; nothing here touches the bench.
"""
import subprocess

import pytest

import conftest

ME = "specter-diy#240~est=6h~hil-campaign"
OTHER = "ccid#101~est=30m~t1-retry-probe"


def _show(holder):
    # labgrid prints the holder as <host>/<user>
    acquired = f"ai-legion-small/{holder}" if holder else "None"
    return "Place 'f469-specter-film':\n  comment: x\n  matches:\n    a/b/*\n" \
           f"  acquired: {acquired}\n  acquired resources:\n  created: x\n"


class _Proc:
    returncode = 0
    stdout = ""
    stderr = ""


def test_holder_is_the_signed_identity(monkeypatch):
    monkeypatch.setattr(conftest, "sh", lambda cmd: _show(ME))
    assert conftest.bench_holder() == ME


def test_free_place_has_no_holder(monkeypatch):
    monkeypatch.setattr(conftest, "sh", lambda cmd: _show(""))
    assert conftest.bench_holder() == ""


def test_the_host_in_front_of_the_holder_is_not_the_identity(monkeypatch):
    monkeypatch.setattr(conftest, "sh", lambda cmd: _show(OTHER))
    assert conftest.bench_holder() == OTHER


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
    monkeypatch.setattr(conftest, "sh", lambda cmd: _show(OTHER))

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
        return _show("")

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
        return _show(ME)

    monkeypatch.setattr(conftest, "sh", fake_sh)

    def no_acquire(*a, **kw):
        raise AssertionError("the place is already ours")

    monkeypatch.setattr(conftest.subprocess, "run", no_acquire)
    bench = conftest.DeviceBench()
    bench.release()
    assert not any("release" in c for c in cmds), "released the daemon's hold"

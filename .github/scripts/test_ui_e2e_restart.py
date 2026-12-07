"""Offline test of ui_e2e.restart_and_check_signed_in with a fake adb (no emulator needed).

    python .github/scripts/test_ui_e2e_restart.py

The fake adb plays one scenario: the app restarts signed in, restarts signed out, crashes
natively, is not terminated by force-stop, or fails to start. The check must pass only for the
first. Run in CI before the emulator step and locally.
"""
import os
import stat
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FAKE = r'''#!/usr/bin/env python3
import os, sys
sc = os.environ["FAKE_SCENARIO"]; state = os.environ["FAKE_STATE"]
a = sys.argv[1:]
def flag(n, v=None):
    p = os.path.join(state, n)
    if v is None: return os.path.exists(p)
    open(p, "w").write(v)
if a[:2] == ["shell", "am"] and a[2] == "force-stop":
    if sc != "survives": flag("stopped", "1")
elif a[:2] == ["shell", "pidof"]:
    print("" if flag("stopped") and not flag("started") else "4242")
elif a[:2] == ["shell", "am"] and a[2] == "start":
    if sc == "start_fails": print("Error: Activity not started"); sys.exit(0)
    flag("started", "1"); print("Starting: Intent\\nStatus: ok\\nComplete")
elif a[:2] == ["logcat", "-d"] and "crash" in a:
    if sc == "crash" and flag("started") and not flag("crash_read"):
        flag("crash_read", "1")
        print("F DEBUG : signal 11 (SIGSEGV), code 1, fault addr 0x0\\nF DEBUG : #00 pc 000 libhermesvm.so")
elif a[:2] == ["shell", "uiautomator"]:
    pass
elif a[0] == "pull":
    if sc in ("ok",):
        body = '<node package="com.vocabist.app" text="Practice" bounds="[0,0][10,10]"/><node package="com.vocabist.app" text="Home" bounds="[0,0][10,10]"/>'
    elif sc == "signed_out":
        body = '<node package="com.vocabist.app" text="Get started" bounds="[0,0][10,10]"/>'
    else:
        body = '<node package="com.google.android.apps.nexuslauncher" text="Phone" bounds="[0,0][10,10]"/>'
    open(a[2], "w").write('<?xml version="1.0"?><hierarchy>' + body + '</hierarchy>')
elif a[0] == "exec-out":
    sys.stdout.write("")
'''


def run(scenario):
    with tempfile.TemporaryDirectory() as d:
        bindir, state = os.path.join(d, "bin"), os.path.join(d, "state")
        os.makedirs(bindir); os.makedirs(state)
        adb = os.path.join(bindir, "adb")
        open(adb, "w").write(FAKE)
        os.chmod(adb, os.stat(adb).st_mode | stat.S_IEXEC)
        env = {**os.environ, "PATH": bindir + os.pathsep + os.environ["PATH"], "FAKE_SCENARIO": scenario, "FAKE_STATE": state}
        code = ("import sys, os; sys.path.insert(0, %r); os.chdir(%r); import ui_e2e as u; u.time.sleep = lambda s: None; "
                "u.step['phase'] = 't'; ok, detail = u.restart_and_check_signed_in('t', secs=4); print(ok); print(detail)") % (HERE, d)
        out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
        assert out.returncode == 0, out.stderr
        ok, detail = out.stdout.strip().splitlines()[-2:] if out.stdout.strip().count("\n") else (out.stdout.strip(), "")
        return ok == "True", detail


def main():
    expect = {"ok": (True, ""), "signed_out": (False, "signed out"), "crash": (False, "crashed"),
              "survives": (False, "still running"), "start_fails": (False, "Status: ok")}
    failed = 0
    for sc, (want_ok, want_text) in expect.items():
        ok, detail = run(sc)
        good = ok == want_ok and want_text in detail
        failed += not good
        print(("PASS " if good else "FAIL ") + f"{sc}: ok={ok} detail={detail!r}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

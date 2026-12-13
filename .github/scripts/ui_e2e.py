"""Authenticated Android UI checks for the Vocabist release build on an emulator (CI only).

Drives the app with adb (uiautomator dumps, taps, text input, deep links) against the
throwaway end-to-end API (.github/scripts/e2e-stack.sh), signed in with test accounts
that exist only in that database. Evidence (screenshots, UI dumps) goes to ./smoke/ui/.

    python ui_e2e.py base      # NVIDIA and Azure not configured
    python ui_e2e.py nvidia    # API restarted with the local NVIDIA stub
    python ui_e2e.py admin     # app data cleared, signed in as the test administrator

Each check is recorded in smoke/ui-results.json; a failed check does not stop the others.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

PKG = "com.vocabist.app"
OUT = os.path.join("smoke", "ui")
RESULTS = os.path.join("smoke", "ui-results.json")
LEARNER = ("e2e-learner@example.com", "e2e-learner-pass-1")
ADMIN = ("e2e-admin@example.com", "e2e-admin-pass-1")
os.makedirs(OUT, exist_ok=True)
results: list = []
diagnostics: list = []
step = {"n": 0, "phase": "x"}
_size = {}


def screen():
    if not _size:
        m = re.search(r"(\d+)x(\d+)", adb("shell", "wm", "size"))
        _size["w"], _size["h"] = (int(m.group(1)), int(m.group(2))) if m else (1080, 2400)
    return _size["w"], _size["h"]


def adb(*args, check=False, timeout=60):
    return subprocess.run(["adb", *args], capture_output=True, text=True, timeout=timeout, check=check).stdout


def snap(name):
    step["n"] += 1
    base = os.path.join(OUT, f"{step['phase']}-{step['n']:02d}-{name}")
    adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
    adb("pull", "/sdcard/ui.xml", base + ".xml")
    with open(base + ".png", "wb") as f:
        f.write(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True, timeout=60).stdout)
    try:
        return ET.parse(base + ".xml").getroot()
    except (ET.ParseError, FileNotFoundError):
        return ET.Element("hierarchy")


def nodes(root):
    return list(root.iter("node"))


def label(n):
    return " ".join(x for x in (n.get("text"), n.get("content-desc"), n.get("resource-id")) if x)


def find(root, text, exact=False):
    for n in nodes(root):
        for v in (n.get("text") or "", n.get("content-desc") or "", (n.get("resource-id") or "").split("/")[-1]):
            if (v == text) if exact else (text.lower() in v.lower()):
                return n
    return None


def center(n):
    x1, y1, x2, y2 = map(int, re.findall(r"\d+", n.get("bounds")))
    return (x1 + x2) // 2, (y1 + y2) // 2


def tap(n):
    x, y = center(n)
    adb("shell", "input", "tap", str(x), str(y))
    time.sleep(1.5)


def wait_for(texts, secs=45, name="wait"):
    texts = [texts] if isinstance(texts, str) else texts
    end = time.time() + secs
    root = None
    while time.time() < end:
        root = snap(name)
        for t in texts:
            n = find(root, t)
            if n is not None:
                return n, root
        time.sleep(2)
    return None, root


def scroll_to(text, tries=8, name="scroll"):
    """Scroll until `text` is visible in the upper 70% of the screen (clear of sticky
    bottom bars, so a tap lands on it)."""
    for _ in range(tries):
        root = snap(name)
        n = find(root, text)
        if n is not None and center(n)[1] < screen()[1] * 0.7:
            return n, root
        w, h = screen()
        adb("shell", "input", "swipe", str(w // 2), str(int(h * 0.65)), str(w // 2), str(int(h * 0.35)), "400")
        time.sleep(1)
    return (n, root) if n is not None else (None, root)


def open_link(path):
    adb("shell", "am", "start", "-W", "-a", "android.intent.action.VIEW", "-d", f"vocabist://{path}", PKG)
    time.sleep(3)


def record(name, ok, detail=""):
    results.append({"check": name, "ok": bool(ok), "detail": str(detail)[:300]})
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""))
    return ok


def foreground_is_app(root):
    return any((n.get("package") or "") == PKG for n in nodes(root))


def permission_dialog(root):
    return any("permissioncontroller" in (n.get("package") or "") for n in nodes(root))


def launch():
    """Start the launcher activity and wait for it (same command as emulator-smoke.sh)."""
    out = adb("shell", "am", "start", "-W", "-n", f"{PKG}/.MainActivity")
    time.sleep(2)
    return out


def app_pid():
    return adb("shell", "pidof", PKG).strip()


def new_crashes(tag):
    """Native/Java crash reports since the last call (logcat crash buffer), saved as evidence."""
    out = adb("logcat", "-d", "-b", "crash")
    adb("logcat", "-b", "crash", "-c")
    if out.strip():
        with open(os.path.join("smoke", f"crash-{step['phase']}-{tag}.txt"), "w") as f:
            f.write(out)
    return out


def crash_summary(text):
    keep = [l for l in text.splitlines() if re.search(r"signal \d+|Abort message|Cause:|#0[0-4] |FATAL EXCEPTION|Exception:", l)]
    return " / ".join(x.split(": ", 1)[-1].strip() for x in keep[:6])


def restart_and_check_signed_in(tag, secs=90):
    """Terminate the app (verified: no process left), start it again and require the signed-in
    tab bar, with no welcome screen. Returns (ok, detail)."""
    new_crashes(tag + "-before")
    adb("shell", "am", "force-stop", PKG)
    time.sleep(2)
    if app_pid():
        return False, "the app process was still running after force-stop"
    out = launch()
    if "Status: ok" not in out:
        return False, "am start did not report Status: ok: " + out.strip()[-200:]
    n, root = wait_for(["Practice", "Get started"], secs, tag)
    crashed = new_crashes(tag)
    if crashed.strip():
        return False, "app crashed after relaunch: " + crash_summary(crashed)
    if n is None or not foreground_is_app(root):
        return False, "app not in the foreground after relaunch (pid %s)" % (app_pid() or "none")
    if find(root, "Get started") is not None:
        return False, "signed out after relaunch (welcome screen shown)"
    if find(root, "Practice", exact=True) is None:
        return False, "tab bar not shown after relaunch"
    return True, ""


def type_into(n, text):
    tap(n)
    adb("shell", "input", "text", text.replace(" ", "%s"))
    time.sleep(0.5)


def keyboard_shown():
    return "mInputShown=true" in adb("shell", "dumpsys", "input_method")


def hide_keyboard():
    if keyboard_shown():
        adb("shell", "input", "keyevent", "4")        # BACK closes the keyboard only
        time.sleep(1)


def sign_in(email, password):
    n, root = wait_for(["I already have an account", "Log in"], 120, "welcome")
    if not record("app starts and shows the welcome or sign-in screen", n is not None):
        return False
    if find(root, "I already have an account") is not None:
        tap(find(root, "I already have an account"))
    _, root = wait_for("Password", 30, "sign-in")
    fields = [x for x in nodes(root) if x.get("class") == "android.widget.EditText"]
    if not record("sign-in form shown", len(fields) >= 2, len(fields)):
        return False
    type_into(fields[0], email)
    type_into(fields[1], password)
    hide_keyboard()
    root = snap("sign-in-filled")
    btn = find(root, "Log in", exact=True)
    if btn is None:
        btn = find(root, "login-submit-button")
    if btn is None:
        return record("log in button", False)
    tap(btn)
    n, root = wait_for(["Practice", "Discover"], 60, "home")
    return record(f"signed in as {email.split('@')[0]} (tab bar shown)", n is not None and find(root, "Get started") is None)


LOOKUP_DONE = ["Save word", "Saved", "No definition found", "Try again"]


def article_lookup():
    """Phase 7.2: tap a word in an article; the sheet must end in a definition, "not found" or
    an error with Try again within 25 s (never an endless spinner), and the article stays."""
    open_link("read/a-busy-saturday")
    n, root = wait_for("Tap a word", 30, "article")
    body = max((x for x in nodes(root) if len(x.get("text") or "") > 200), key=lambda x: len(x.get("text")), default=None)
    if n is None or body is None:
        return record("article word lookup finishes (no endless spinner)", False, "article body not found")
    x1, y1, x2, y2 = map(int, re.findall(r"\d+", body.get("bounds")))
    adb("shell", "input", "tap", str(x1 + 12), str(y1 + 10))          # the first word of the text
    t0 = time.time()
    done, root = wait_for(LOOKUP_DONE, 25, "lookup")
    record("article word lookup finishes (no endless spinner)", done is not None,
           f"after {time.time() - t0:.0f}s" if done is None else "")
    shown = next((t for t in LOOKUP_DONE if find(root, t) is not None), None)
    print(f"INFO lookup ended in: {shown} after {time.time() - t0:.1f}s")
    adb("shell", "input", "keyevent", "4")                              # close the sheet
    n, root = wait_for("Tap a word", 15, "article-after")
    record("article still open after closing the word sheet", n is not None and find(root, "Save word") is None)


def chip_selected(root, label):
    n = next((x for x in nodes(root) if (x.get("text") or "").startswith(label) or (x.get("content-desc") or "").startswith(label)), None)
    if n is None:
        return None
    if n.get("selected") == "true":
        return True
    # the label may sit in a child of the selectable chip
    parent = {c: p for p in root.iter() for c in p}
    p = parent.get(n)
    while p is not None and p.tag == "node":
        if p.get("selected") == "true":
            return True
        p = parent.get(p)
    return False



# ---- global scroll reset (frontend/src/components/Scrollable.tsx), on the device ------------
def _bounds(n):
    return list(map(int, re.findall(r"\d+", n.get("bounds"))))


def top_text(root):
    """The topmost text of the app content (below the status bar, above the tab bar)."""
    w, h = screen()
    best = None
    for n in nodes(root):
        t = (n.get("text") or "").strip()
        if not t or n.get("package") != PKG:
            continue
        x1, y1, x2, y2 = _bounds(n)
        if y1 < h * 0.05 or y2 > h * 0.86 or x2 - x1 < 20:
            continue
        if best is None or y1 < best[1]:
            best = (t, y1)
    return best


def position(root, ref):
    """y of the reference text now, or None when it is scrolled out of view."""
    n = find(root, ref[0], exact=True) if ref else None
    return _bounds(n)[1] if n is not None else None


def at_top(root, ref, tol=8):
    y = position(root, ref)
    if y is None:
        return False, f"'{ref[0] if ref else '?'}' not visible (screen not at the top)"
    return abs(y - ref[1]) <= tol, f"'{ref[0]}' at y={y}; at the top it is at y={ref[1]}"


def scroll_content(times=3):
    w, h = screen()
    for _ in range(times):
        adb("shell", "input", "swipe", str(w // 2), str(int(h * 0.72)), str(w // 2), str(int(h * 0.28)), "300")
    time.sleep(1.2)


def tab_centers(root):
    """Where to tap each tab: just inside the top edge of its tab button. The tab bar sits on
    the bottom edge of a small emulator screen, inside the system gesture area; taps near the
    labels (about 25 px from the bottom) were taken as a HOME gesture in fast sequences
    (system log: HOME intent from the launcher, no crash). Falls back to just above the label."""
    out = {}
    for label_ in ("Home", "Discover", "Practice", "Saved", "Profile"):
        buttons = [n for n in nodes(root) if (n.get("content-desc") or "") == label_ and n.get("clickable") == "true"]
        hits = [n for n in nodes(root) if (n.get("text") or "") == label_ or (n.get("content-desc") or "") == label_]
        if buttons:
            n = max(buttons, key=lambda n: center(n)[1])
            out[label_] = (center(n)[0], _bounds(n)[1] + 6)
        elif hits:
            n = max(hits, key=lambda n: center(n)[1])
            x, _ = center(n)
            out[label_] = (x, max(_bounds(n)[1] - 14, 0))
    return out


def scroll_reset_checks():
    """Every screen starts at the top when entered or re-entered (tabs, re-tap, pushed screen
    and back, rapid switching), and normal scrolling is left alone."""
    open_link("home")
    n, root = wait_for(["words practised today", "today's plan", "Nothing left in today's plan", "Explore vocabulary"], 30, "sr-home")
    tabs = tab_centers(root)
    if len(tabs) < 5:
        return record("scroll reset: tab bar found", False, sorted(tabs))

    def press(label_, wait=1.5):
        x, y = tabs[label_]
        adb("shell", "input", "tap", str(x), str(y))
        time.sleep(wait)
        return snap(f"sr-{label_.lower()}")

    root = press("Home")
    home_top = top_text(root)

    # 1. Home -> Discover -> Home, after scrolling Home down
    scroll_content()
    moved = position(snap("sr-home-scrolled"), home_top) != home_top[1]
    root = press("Discover", 2.5)
    disc_top = top_text(root)
    ok, detail = at_top(press("Home"), home_top)
    record("scroll reset: Home -> Discover -> Home starts at the top", moved and ok,
           detail if moved else f"Home did not scroll ({detail})")

    # 2. re-tapping the selected tab scrolls to the top
    scroll_content()
    moved = position(snap("sr-home-scrolled-2"), home_top) != home_top[1]
    ok, detail = at_top(press("Home", 2.0), home_top)
    record("scroll reset: tapping the selected tab scrolls it to the top", moved and ok,
           detail if moved else f"Home did not scroll ({detail})")

    # 3. Home -> Profile -> Home, and Profile reopened at the top
    root = press("Profile", 2.5)
    prof_top = top_text(root)
    scroll_content()
    moved = position(snap("sr-profile-scrolled"), prof_top) != prof_top[1]
    ok_home, d_home = at_top(press("Home"), home_top)
    ok_prof, d_prof = at_top(press("Profile"), prof_top)
    record("scroll reset: Home -> Profile -> Home, and Profile reopened at the top", moved and ok_home and ok_prof,
           f"home: {d_home}; profile: {d_prof}" if moved else f"Profile did not scroll ({d_prof})")

    # 4. Practice -> a pushed screen (Read) -> back
    root = press("Practice", 2.5)
    prac_top = top_text(root)
    scroll_content()
    moved = position(snap("sr-practice-scrolled"), prac_top) != prac_top[1]
    open_link("read")
    wait_for(["Read", "Reading"], 20, "sr-read")
    adb("shell", "input", "keyevent", "4")
    time.sleep(2)
    root = snap("sr-practice-back")
    ok, detail = at_top(root, prac_top)
    record("scroll reset: Practice -> Read -> back starts Practice at the top",
           moved and ok and foreground_is_app(root), detail if moved else f"Practice did not scroll ({detail})")

    # 5. Discover reopened (it was opened in step 1) starts at the top
    ok, detail = at_top(press("Discover", 2.5), disc_top)
    record("scroll reset: a previously visited tab reopens at the top", ok, detail)

    # 6. rapid repeated tab switching: no crash, the last destination at the top
    new_crashes("sr-before-rapid")
    adb("logcat", "-c")
    sequence = ("Home", "Discover", "Practice", "Saved", "Profile", "Home", "Practice", "Home", "Discover", "Home",
                "Profile", "Home")
    # Diagnostic (not gated): the same taps with no gap at all, as fast as adb can send them. The
    # system log shows what moved the app if it leaves the foreground (crash, finish, HOME intent).
    for label_ in sequence:
        x, y = tabs[label_]
        adb("shell", "input", "tap", str(x), str(y))
    time.sleep(2.5)
    burst_root = snap("sr-burst")
    burst_ok = foreground_is_app(burst_root)
    log = adb("logcat", "-d", "-v", "brief")
    with open(os.path.join(OUT, "sr-burst-logcat.txt"), "w") as f:
        f.write(log[-60000:])
    why = [l.strip() for l in log.splitlines()
           if re.search(r"HOME|moveTaskToBack|finishActivity|Force finishing|onBackPressed|KEYCODE_BACK|"
                        r"gesture|Back gesture|BackNavigation|FATAL|ANR", l)][-6:]
    diagnostics.append({"check": f"zero-gap burst of {len(sequence)} tab taps: app {'stayed' if burst_ok else 'LEFT the foreground'}",
                        "failures": [] if burst_ok else why})
    print(f"INFO {diagnostics[-1]['check']}" + ("" if burst_ok else f" — {why}"))
    if not burst_ok:
        launch()
        wait_for(["words practised today", "today's plan", "Nothing left in today's plan", "Explore vocabulary"], 30, "sr-burst-relaunch")
    # Gated: rapid switching at about 3 taps a second, faster than a person taps a tab bar.
    adb("logcat", "-c")
    trace = []
    for label_ in sequence:
        x, y = tabs[label_]
        adb("shell", "input", "tap", str(x), str(y))
        focus = next((l.strip() for l in adb("shell", "dumpsys", "window").splitlines() if "mCurrentFocus" in l), "?")
        trace.append(f"{label_}@{x},{y}:{'app' if PKG in focus else focus[-60:]}")
    time.sleep(2.5)
    with open(os.path.join(OUT, "sr-rapid-trace.txt"), "w") as f:
        f.write("\n".join(trace) + "\n\n" + adb("logcat", "-d", "-s", "ActivityTaskManager:*", "WindowManager:*",
                                                     "ReactNativeJS:*", "AndroidRuntime:*")[-20000:])
    root = snap("sr-rapid")
    ok, detail = at_top(root, home_top)
    if not foreground_is_app(root):
        crash = new_crashes("sr-rapid")
        resumed = adb("shell", "dumpsys", "activity", "activities").splitlines()
        resumed = next((l.strip() for l in resumed if "mResumedActivity" in l or "topResumedActivity" in l), "?")
        left = next((t for t in trace if not t.endswith(":app")), "?")
        detail = (f"app not in the foreground after tap {left}; crash: {crash_summary(crash) or 'none'}; "
                  f"resumed: {resumed[:120]}")
        launch()
        wait_for(["words practised today", "today's plan", "Nothing left in today's plan", "Explore vocabulary"], 30, "sr-relaunch")
    record("scroll reset: rapid tab switching ends at the top, app still running", ok and foreground_is_app(root), detail)

    # 7. normal scrolling without navigation is left alone
    scroll_content(2)
    first = position(snap("sr-still-1"), home_top)
    time.sleep(3)
    second = position(snap("sr-still-2"), home_top)
    # the reference text may scroll out of view (None); compare the whole visible layout then
    still_1, still_2 = top_text(snap("sr-still-1b")), None
    time.sleep(2)
    still_2 = top_text(snap("sr-still-2b"))
    ok = (foreground_is_app(snap("sr-still-app")) and first != home_top[1] and first == second
          and still_1 is not None and still_1 == still_2)
    record("scroll reset: scrolling on the same screen is not reset", ok,
           f"after scrolling y={first}, 3 s later y={second}, top y={home_top[1]}; top text {still_1} -> {still_2}")
    press("Home")                                                    # leave Home at the top for later checks


def preferences_checks():
    """Phase 7.2: a preference change is saved on the server and still selected after the app
    restarts; reminders are shown off and cannot be switched on."""
    open_link("preferences")
    n, _ = wait_for("Preferences", 30, "prefs")
    n, root = scroll_to("24-hour", name="prefs-time")
    if n is None:
        return record("a preference change is kept after restart", False, "24-hour option not found")
    tap(n)
    time.sleep(4)
    root = snap("prefs-after-tap")
    record("changing a preference shows no save error", find(root, "Not saved") is None)
    ok, detail = restart_and_check_signed_in("prefs-restart")
    open_link("preferences")
    wait_for("Preferences", 30, "prefs-2")
    n, root = scroll_to("24-hour", name="prefs-time-2")
    record("a preference change is kept after restart", ok and n is not None and chip_selected(root, "24-hour") is True,
           detail or f"selected={chip_selected(root, '24-hour')}")
    n2 = find(root, "Automatic ·")
    if n2 is not None:
        tap(n2)                                                         # leave the default again
        time.sleep(3)
    n, root = scroll_to("Streak reminder", name="prefs-reminders")
    switches = [x for x in nodes(root) if x.get("class") == "android.widget.Switch"]
    reminder_switches = [x for x in switches if x.get("enabled") == "false" and x.get("checked") == "false"]
    record("reminders are shown off and disabled", n is not None and len(reminder_switches) >= 3,
           f"{len(reminder_switches)} disabled-off switches of {len(switches)}")



def brand_captures():
    """Diagnostics (not gated): the splash screen as the app starts, and the launcher icon in the
    app drawer at its real size (this emulator draws 1 px per dp, so 48 dp = 48 px)."""
    adb("shell", "am", "force-stop", PKG)
    adb("shell", "am", "start", "-n", f"{PKG}/.MainActivity")
    for i, wait in enumerate((0.35, 0.5)):
        time.sleep(wait)
        with open(os.path.join(OUT, f"brand-splash-{i}.png"), "wb") as f:
            f.write(subprocess.run(["adb", "exec-out", "screencap", "-p"], capture_output=True, timeout=60).stdout)
    time.sleep(3)
    adb("shell", "input", "keyevent", "KEYCODE_HOME")
    time.sleep(1.5)
    w, h = screen()
    adb("shell", "input", "swipe", str(w // 2), str(int(h * 0.85)), str(w // 2), str(int(h * 0.2)), "300")
    time.sleep(2.5)
    root = snap("brand-launcher")
    icon = next((n for n in nodes(root) if (n.get("text") or n.get("content-desc") or "").strip() == "Vocabist"), None)
    if icon is not None and _bounds(icon)[3] > h * 0.9:      # bottom row is cut off: scroll the drawer a little
        adb("shell", "input", "swipe", str(w // 2), str(int(h * 0.7)), str(w // 2), str(int(h * 0.45)), "400")
        time.sleep(2)
        root = snap("brand-launcher-2")
    icon = next((n for n in nodes(root) if (n.get("text") or n.get("content-desc") or "").strip() == "Vocabist"), None)
    bounds = icon.get("bounds") if icon is not None else None
    diagnostics.append({"check": f"launcher icon captured: {'yes, bounds ' + bounds if bounds else 'Vocabist not found in the app drawer'}",
                        "failures": []})
    print(f"INFO {diagnostics[-1]['check']}")
    adb("shell", "input", "keyevent", "KEYCODE_HOME")
    launch()

def base():
    adb("shell", "pm", "clear", PKG)
    launch()
    if not sign_in(*LEARNER):
        return
    _, root = wait_for(["words practised today", "today's plan", "Nothing left in today's plan", "Explore vocabulary"], 30, "home-plan")
    # The goal card leads with "N of M words practised today" (src/utils/dailyGoal.ts goalLabel);
    # "See today's plan" can be below the fold on a small screen.
    record("Home shows the daily plan", any(find(root, t) is not None for t in ("words practised today", "today's plan", "Nothing left")))

    tab = find(snap("tabs"), "Discover", exact=True)
    if tab is not None:
        tap(tab)
        n, root = wait_for("Search a word", 20, "discover")
        record("Discover opens with search", n is not None)
        field = next((x for x in nodes(root) if x.get("class") == "android.widget.EditText"), None)
        if field is not None:
            type_into(field, "resilient")
            hide_keyboard()
            n, _ = wait_for("recover quickly", 20, "search-results")
            record("vocabulary search finds a word", n is not None)
    open_link("word/resilient")
    n, root = wait_for("recover quickly", 30, "word")
    record("word details open", n is not None and foreground_is_app(root))
    n, root = scroll_to("AI explanations are not available", name="word-coach")
    record("AI Coach without NVIDIA: honest 'not available' state", n is not None and find(root, "Explain it another way") is None)

    tab = find(snap("tabs2"), "Saved", exact=True)
    if tab is not None:
        tap(tab)
        n, _ = wait_for(["resilient", "Save words"], 20, "saved")
        record("Saved words tab", n is not None)

    tab = find(snap("tabs3"), "Practice", exact=True)
    if tab is not None:
        tap(tab)
        n, _ = wait_for("Learn new words", 20, "practice")
        record("Practice tab", n is not None)
        n, _ = scroll_to("Learn from your text", name="practice-lfa")
        record("Learn From Anything visible on Practice (not collapsed)", n is not None)
    open_link("speaking")
    n, root = wait_for("Choose a word", 30, "speaking")
    record("Speaking practice opens with a word picker", n is not None)
    record("no microphone permission prompt without Azure", not permission_dialog(root))
    chip = next((x for x in nodes(root) if re.search(r" · (A1|A2|B1|B2|C1|C2)$", x.get("text") or "")), None)
    if chip is not None:
        tap(chip)
        # Learning Experience Expansion: recording is local and always offered; without Azure there
        # is no Send button, no score, and the microphone is requested only after tapping Record.
        # The "no score" note sits below the fold on small screens, so scroll to it.
        n, root = wait_for("Record yourself", 20, "speaking-word")
        has_record = n is not None and find(root, "Record", exact=True) is not None
        no_prompt = not permission_dialog(root)
        note, root2 = scroll_to("no score is shown", name="speaking-word-note")
        record("listen-and-repeat without Azure (local Record, no Send, no score)",
               has_record and no_prompt and note is not None
               and find(root, "Send for pronunciation feedback") is None
               and find(root2, "Send for pronunciation feedback") is None,
               f"record={has_record} prompt={not no_prompt} note={note is not None}")
    else:
        record("listen-and-repeat without Azure (local Record, no Send, no score)", False, "no word chip")
    open_link("visual-capture")
    n, root = wait_for("not available right now", 30, "visual")
    record("photo capture without NVIDIA: says so and offers text import", n is not None and find(root, "Paste text or upload a PDF") is not None)
    open_link("import")
    n, root = wait_for("Paste your text", 30, "import")
    field = next((x for x in nodes(root) if x.get("class") == "android.widget.EditText"), None)
    if field is not None:
        type_into(field, "A resilient learner stays meticulous")
        hide_keyboard()
        b = find(snap("import-filled"), "Find words")
        if b is not None:
            tap(b)
            n, _ = wait_for(["New", "Known", "Learning"], 30, "import-result")
            record("text import finds words", n is not None)
    else:
        record("text import finds words", False, "no input")
    open_link("read")
    n, _ = wait_for(["Morning", "A Busy Saturday", "My New Neighbour", "min"], 30, "read")
    record("reading list opens", n is not None)
    article_lookup()
    scroll_reset_checks()
    preferences_checks()
    open_link("expressions")
    n, _ = wait_for("put off", 30, "expressions")
    record("phrasal verbs list shows the published one", n is not None)
    open_link("paths")
    n, _ = wait_for("Learning paths", 30, "paths")
    record("learning paths open", n is not None)
    open_link("scenarios")
    n, _ = wait_for("Real-world English", 30, "scenarios")
    record("scenarios open", n is not None)
    open_link("admin")
    n, root = wait_for(["Sign out", "Profile"], 30, "admin-as-learner")
    record("non-admin is redirected away from admin screens", find(root, "Admin Control Center") is None and n is not None)
    brand_captures()
    ok, detail = restart_and_check_signed_in("relaunch")
    record("still signed in after the app restarts", ok, detail)
    # Diagnostics (not one of the gated checks): more terminate/relaunch cycles, so an
    # intermittent start-up crash shows up with its crash report instead of hiding.
    cycles = int(os.environ.get("UI_RESTART_CYCLES", "5"))
    outcomes = [restart_and_check_signed_in(f"restart-loop-{i}") for i in range(cycles)]
    diagnostics.append({"check": f"extra terminate/relaunch cycles: {sum(o for o, _ in outcomes)}/{cycles} signed in",
                        "failures": [d for o, d in outcomes if not o]})
    print(f"INFO {diagnostics[-1]['check']}" + (f" — {diagnostics[-1]['failures']}" if diagnostics[-1]['failures'] else ""))


def nvidia():
    ok, detail = restart_and_check_signed_in("relaunch-nvidia")
    if not ok:
        record("app restarts signed in before the NVIDIA checks", False, detail)
    open_link("word/meticulous")
    n, root = scroll_to("Explain it another way", name="coach-button")
    if record("AI Coach offered when NVIDIA is configured", n is not None):
        tap(n)
        n, _ = wait_for("Another explanation", 60, "coach-result")
        record("AI Coach shows an explanation", n is not None)


def admin():
    adb("shell", "pm", "clear", PKG)
    launch()
    if not sign_in(*ADMIN):
        return
    open_link("admin")
    n, _ = wait_for("Admin Control Center", 45, "admin")
    record("admin dashboard opens for an administrator", n is not None)
    n, _ = scroll_to("Provider readiness", tries=16, name="admin-nav")   # the admin list grew (AI section); 8 swipes no longer reach it
    if n is not None:
        tap(n)
        n, _ = wait_for("configured", 30, "providers")       # header "N of M configured": the screen has loaded
        # "Other services" (with the missing settings) is below the AI inference and Model health
        # sections, so scroll to it; every screen passed on the way is checked for secret values.
        roots, missing = [], None
        for _ in range(12):
            root = snap("providers")
            roots.append(root)
            m = find(root, "AZURE_SPEECH_KEY")
            if m is not None:
                missing = m
                break
            w, h = screen()
            adb("shell", "input", "swipe", str(w // 2), str(int(h * 0.65)), str(w // 2), str(int(h * 0.35)), "400")
            time.sleep(1)
        record("provider readiness shows missing settings by name",
               missing is not None and "Missing settings" in (missing.get("text") or ""),
               "" if missing is not None else "AZURE_SPEECH_KEY not found on the readiness screen")
        record("provider readiness shows no secret values", roots and all(find(r, "e2e-stub-key") is None for r in roots))
    else:
        record("provider readiness reachable", False)
    open_link("admin/prereview")
    n, _ = wait_for("NVIDIA pre-review", 30, "prereview")
    record("NVIDIA pre-review screen opens", n is not None)
    # AI administration screens: opened and read only (no Ping, no Check now, no saves)
    open_link("admin/budgets")
    n, root = wait_for("Shared by every server instance", 45, "ai-budgets")
    record("AI Budgets reports the shared PostgreSQL ledger", n is not None)
    record("AI Budgets shows the UTC reset", root is not None and find(root, "00:00 UTC") is not None)
    n, _ = scroll_to("Daily limit", tries=6, name="ai-budgets-rows")
    record("AI Budgets shows per-task daily limits", n is not None)
    open_link("admin/health")
    n, root = wait_for("Auto-Pinger", 45, "ai-health")
    record("AI Model Health shows the Auto-Pinger", n is not None)
    on, _ = scroll_to("Turn Auto-Pinger on", tries=4, name="ai-health-switch")
    record("Auto-Pinger is off by default", on is not None)
    open_link("admin/models")
    wait_for("Providers & Models", 45, "ai-models")
    n, _ = scroll_to("Admin switch", tries=6, name="ai-models-facts")       # the per-model diagnosis facts
    record("Providers & Models shows per-model diagnostics", n is not None)
    open_link("admin/routing")
    n, _ = wait_for("Primary → fallback chain per task", 45, "ai-routing")
    record("Task Routing opens", n is not None)


def main():
    phase = sys.argv[1]
    step["phase"] = phase
    adb("logcat", "-b", "crash", "-c")
    t0 = time.time()
    try:
        {"base": base, "nvidia": nvidia, "admin": admin}[phase]()
    except Exception as e:
        record(f"{phase}: unexpected error", False, f"{type(e).__name__}: {e}")
    prev = json.load(open(RESULTS)) if os.path.exists(RESULTS) else []
    json.dump(prev + [{**r, "phase": phase} for r in results], open(RESULTS, "w"), indent=1)
    if diagnostics:
        dpath = os.path.join("smoke", "ui-diagnostics.json")
        dprev = json.load(open(dpath)) if os.path.exists(dpath) else []
        json.dump(dprev + [{**d, "phase": phase} for d in diagnostics], open(dpath, "w"), indent=1)
    failed = [r for r in results if not r["ok"]]
    print(f"ui {phase}: {len(results) - len(failed)} passed, {len(failed)} failed in {time.time() - t0:.0f}s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

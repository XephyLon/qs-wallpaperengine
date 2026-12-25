#!/usr/bin/env python3
"""An asynchronous Loader must let other work run while it builds.

Upstream's QsIncubationController posts the next slice as an event, and Qt
handles an event posted during delivery in that same delivery, so with a window
open nothing else ran until the whole component was built (upstream issue
1473). Checks the patch bootstrap.sh applies and, where a built Quickshell is
present, the behaviour itself. The behaviour is counted, not timed: before the
patch a 1 ms timer gets no turn at all during the load, on any machine.
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = (ROOT / "bootstrap.sh").read_text()
APPLIED = ROOT / "build/quickshell/src/core/incubator.cpp"
BINARY = Path(os.environ.get("QS_BIN", ROOT / "build/quickshell/build2/src/quickshell"))

UPSTREAM = """void QsIncubationController::incubateLater() {
	if (this->followRenderloop) {
		if (this->timerId != 0) {
			this->killTimer(this->timerId);
			this->timerId = 0;
		}

		// Incubate again at the end of the event processing queue
		QMetaObject::invokeMethod(this, &QsIncubationController::incubate, Qt::QueuedConnection);
	} else if (this->timerId == 0) {
		this->timerId = this->startTimer(this->incubationTime);
	}
}
"""


def patch_script():
    start = BOOTSTRAP.index("# Asynchronous loading that lets other work run")
    body = BOOTSTRAP.index("<<'PY'\n", start) + len("<<'PY'\n")
    return BOOTSTRAP[body:BOOTSTRAP.index("\nPY\n", body) + 1]


def apply(source):
    with tempfile.TemporaryDirectory() as d:
        target = Path(d) / "incubator.cpp"
        target.write_text(source)
        run = subprocess.run([sys.executable, "-", str(target)], input=patch_script(),
                             capture_output=True, text=True)
        return run.returncode, target.read_text(), run.stderr


def check_patch():
    code, once, _ = apply(UPSTREAM)
    assert code == 0
    assert "invokeMethod" not in once, "the next slice is still posted as an event"
    assert once.count("this->startTimer(this->incubationTime)") == 1
    assert once.count("{") == once.count("}")
    # A second bootstrap over the same tree changes nothing.
    assert apply(once)[:2] == (0, once)
    # Upstream code that no longer looks like this stops the build.
    code, same, err = apply(UPSTREAM.replace("followRenderloop", "renamed"))
    assert code != 0 and "anchor" in err and "renamed" in same


def turns_during_load(binary):
    with tempfile.TemporaryDirectory() as d:
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": d,
               "DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent",
               "QT_QPA_PLATFORM": "offscreen", "QSG_RENDER_LOOP": "threaded",
               "QS_DISABLE_CRASH_HANDLER": "1"}
        for name in ("RUNTIME_DIR", "CONFIG_HOME", "CACHE_HOME", "DATA_HOME", "STATE_HOME"):
            path = Path(d) / name.lower()
            path.mkdir(mode=0o700)
            env[f"XDG_{name}"] = str(path)
        out = subprocess.run([str(binary), "--no-color", "-p", str(ROOT / "test/async_load.qml")],
                             env=env, capture_output=True, text=True, timeout=300)
    found = re.search(r"turns during the load: (\d+)", out.stdout + out.stderr)
    assert found, f"the harness did not finish:\n{out.stdout}{out.stderr}"
    return int(found.group(1))


def main():
    check_patch()
    if not (APPLIED.is_file() and "EMBED PATCH: let other work run" in APPLIED.read_text()
            and os.access(BINARY, os.X_OK)):
        print("incubator patch: PASS (no built tree with it, behaviour not run)")
        return
    turns = turns_during_load(BINARY)
    assert turns > 0, "a 1 ms timer got no turn while 8000 items loaded"
    print(f"incubator patch: PASS (behaviour: {turns} turns during the load)")


if __name__ == "__main__":
    main()

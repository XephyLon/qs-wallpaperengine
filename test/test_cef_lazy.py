#!/usr/bin/env python3
"""libcef.so is loaded by the first CEF call, and by nothing before it.

Runs the real generator against a small stand-in library, builds what it
wrote the way the engine is built, and calls through it. No Chromium needed.
"""
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GENERATOR = ROOT / "we-cef-lazy/gen_cef_lazy.py"
BOOTSTRAP = (ROOT / "bootstrap.sh").read_text()
# The flags WE compiles with that can break generated code.
FLAGS = ["-std=c++20", "-O2", "-fPIC", "-Wall", "-Werror", "-fno-threadsafe-statics",
         "-fdata-sections", "-ffunction-sections"]

FAKE_CEF = r"""
#include <stdarg.h>
#include <stdio.h>
__attribute__((constructor)) static void loaded(void) { fputs("[cef loaded]", stdout); }
int cef_add(int a, int b) { return a + b; }
double cef_many(int a, long b, void* c, int d, int e, int f, long g, long h,
                double i, double j, double k, double l, double m, double n, double o, double p, double q) {
    return a + b + (long) c + d + e + f + g + h + i + j + k + l + m + n + o + p + q;
}
int cef_sum(int count, ...) {
    va_list args; va_start(args, count);
    double total = 0;
    for (int i = 0; i < count; i++) total += va_arg(args, double);
    va_end(args);
    return (int) total;
}
int not_cef(void) { return 1; }
"""

# Stands in for the engine: the only thing allowed to see the cef_* names.
ENGINE = r"""
#include <string>
#include <thread>
std::string wpeCefLazyLoad ();
extern "C" {
int cef_add (int, int);
double cef_many (int, long, void*, int, int, int, long, long,
		 double, double, double, double, double, double, double, double, double);
int cef_sum (int, ...);
}
__attribute__ ((visibility ("default"))) std::string engineCheck () { return wpeCefLazyLoad (); }
__attribute__ ((visibility ("default"))) int engineAdd (int a, int b) { return cef_add (a, b); }
__attribute__ ((visibility ("default"))) double engineMany () {
    return cef_many (1, 2, (void*) 3, 4, 5, 6, 7, 8, .5, 1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5, 8.5);
}
__attribute__ ((visibility ("default"))) int engineSum () { return cef_sum (3, 1.0, 2.0, 4.0); }
"""

HOST = r"""
#include <cstdio>
#include <cstring>
#include <string>
#include <thread>
#include <vector>
std::string engineCheck (); int engineAdd (int, int); double engineMany (); int engineSum ();
int main (int, char** argv) {
    std::printf ("started;");
    std::fflush (stdout);
    const char* what = argv[1];
    if (std::strcmp (what, "nothing") == 0) return 0;
    if (std::strcmp (what, "check") == 0) { std::printf ("%s", engineCheck ().c_str ()); return 0; }
    if (std::strcmp (what, "many") == 0) std::printf ("%g;", engineMany ());
    if (std::strcmp (what, "sum") == 0) std::printf ("%d;", engineSum ());
    if (std::strcmp (what, "threads") == 0) {
	std::vector<std::thread> threads;
	int results[8] = {};
	for (int i = 0; i < 8; i++) threads.emplace_back ([&results, i] { results[i] = engineAdd (i, 1); });
	for (auto& thread : threads) thread.join ();
	for (int r : results) std::printf ("%d,", r);
    }
    if (std::strcmp (what, "add") == 0) std::printf ("%d;%d;", engineAdd (40, 2), engineAdd (1, 1));
    return 0;
}
"""


def run(*args, **kw):
    return subprocess.run([str(a) for a in args], check=True, capture_output=True, text=True, **kw).stdout


def needed(path):
    return [l.split("[")[1].rstrip("]") for l in run("readelf", "-dW", path).splitlines() if "(NEEDED)" in l]


def check_bootstrap():
    # Applied by the script that prepares the tree, and refusing to go on
    # without its anchors: a no-op here ships the old cost with nothing to see.
    start = BOOTSTRAP.index("# libcef.so only when it is used")
    block = BOOTSTRAP[start:BOOTSTRAP.index("\nPY\n", start)]
    assert "gen_cef_lazy.py" in block
    assert block.count('sys.exit("EMBED PATCH:') >= 2
    assert "wpeCefLazyLoad" in block


def check_built_tree():
    lib = ROOT / "build/linux-wallpaperengine/build/output/liblinux-wallpaperengine-lib.so"
    if not (lib.is_file() and (ROOT / "build/linux-wallpaperengine/build/generated/cef_lazy.cpp").is_file()):
        return "no built tree"
    assert "libcef.so" not in needed(lib), "the built engine still links libcef.so"
    undefined = [l for l in run("nm", "-D", "--undefined-only", lib).splitlines() if " cef_" in l]
    assert not undefined, f"left for the loader to find: {undefined[:3]}"
    return "built tree"


def main():
    check_bootstrap()
    if platform.machine() != "x86_64" or shutil.which("g++") is None:
        print("cef lazy: SKIP (needs g++ on x86_64); bootstrap block: PASS")
        return

    with tempfile.TemporaryDirectory() as name:
        d = Path(name)
        (d / "cef.c").write_text(FAKE_CEF)
        (d / "engine.cpp").write_text(ENGINE)
        (d / "host.cpp").write_text(HOST)
        run("gcc", "-shared", "-fPIC", d / "cef.c", "-o", d / "libcef.so")
        run("python3", GENERATOR, d / "libcef.so", d / "lazy.cpp")
        assert '"not_cef"' not in (d / "lazy.cpp").read_text()
        run("g++", *FLAGS, "-shared", "-Wl,--gc-sections", "-Wl,-z,now", d / "engine.cpp", d / "lazy.cpp",
            "-o", d / "libengine.so")
        run("g++", *FLAGS, d / "host.cpp", d / "libengine.so", f"-Wl,-rpath,{d}", "-o", d / "host")
        assert "libcef.so" not in needed(d / "libengine.so")
        exported = run("nm", "-D", "--defined-only", d / "libengine.so")
        assert " cef_" not in exported, "the stand-ins must not be visible to libcef.so itself"

        env = dict(os.environ, LD_BIND_NOW="1")
        env.pop("LD_LIBRARY_PATH", None)
        host = lambda what: run(d / "host", what, env=env)
        assert host("nothing") == "started;"
        assert host("add") == "started;[cef loaded]42;2;"
        # Integer, pointer, stack and vector arguments all survive the load.
        assert host("many") == "started;[cef loaded]76.5;"
        assert host("sum") == "started;[cef loaded]7;"
        assert host("threads") == "started;[cef loaded]1,2,3,4,5,6,7,8,"
        assert host("check") == "started;[cef loaded]"

        # Without the library everything that does not need it still runs, and
        # what does need it is told why.
        (d / "libcef.so").unlink()
        assert host("nothing") == "started;"
        assert "libcef.so" in host("check")
        lost = subprocess.run([str(d / "host"), "add"], env=env, capture_output=True, text=True)
        assert lost.returncode != 0 and "cef_add needs Chromium" in lost.stderr

        # A library that lacks one function is refused as a whole.
        (d / "cef.c").write_text(FAKE_CEF.replace("cef_sum", "cef_other"))
        run("gcc", "-shared", "-fPIC", d / "cef.c", "-o", d / "libcef.so")
        assert "has no cef_sum" in host("check")

    print(f"cef lazy: PASS ({check_built_tree()})")


if __name__ == "__main__":
    main()

"""Runs every test, many at the same time: python tests/run.py [part of a name]"""
import os
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent


def names(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from names(test)
        else:
            yield test.id()


def run(name):
    done = subprocess.run([sys.executable, "-m", "unittest", name], cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    return name, done.returncode, done.stdout


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    began, wanted = time.monotonic(), sys.argv[1] if len(sys.argv) > 1 else ""
    found = [n for n in names(unittest.defaultTestLoader.discover(str(HERE))) if wanted in n]
    # The ones with a stand-in mostly wait, so each gets a process. Those of test_app are quick, so they go per class.
    jobs = sorted({n if not n.startswith("test_app") else n.rsplit(".", 1)[0] if not wanted else n for n in found})
    with ThreadPoolExecutor(min(16, os.cpu_count() or 4)) as pool:
        results = list(pool.map(run, jobs))
    bad = [r for r in results if r[1]]
    for name, _, text in bad:
        print(f"=== {name}\n{text[-2500:]}")
    print(f"{len(found)} tests in {time.monotonic() - began:.0f}s:", "FAILED: " + ", ".join(r[0] for r in bad) if bad or not found else "OK")
    sys.exit(bool(bad) or not found)

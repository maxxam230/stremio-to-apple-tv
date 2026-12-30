"""A hidden Edge for a test, with a debugging port that only this PC can reach."""
import only_this_pc  # noqa: F401  first: it locks the network and the settings file
import asyncio
import os
import subprocess
import tempfile
from pathlib import Path

EDGE = next((p for place in ("ProgramFiles(x86)", "ProgramFiles") if (p := Path(os.environ.get(place, "-")) / "Microsoft/Edge/Application/msedge.exe").exists()), None)


async def open_edge(test, address):
    """Open this address, until the test is over. Returns the debugging port."""
    folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    test.addCleanup(folder.cleanup)
    edge = subprocess.Popen([str(EDGE), "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={folder.name}", "--no-first-run", "--disable-background-networking",
                             "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "--window-size=1200,800", address], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    test.addCleanup(edge.wait, 10)
    test.addCleanup(edge.terminate)
    known = Path(folder.name) / "DevToolsActivePort"
    for _ in range(200):
        await asyncio.sleep(0.1)
        try:
            return known.read_text().split()[0]
        except (OSError, IndexError):
            continue  # it isn't there yet, or Edge is still writing it
    raise AssertionError("Edge did not open")

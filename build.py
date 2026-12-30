"""Makes the program and the download in dist/. Run it on Windows: python build.py"""
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile
from importlib.metadata import distributions
from pathlib import Path

import PyInstaller.__main__

sys.path.insert(0, str(Path(__file__).resolve().parent / "app"))
from version import VERSION  # noqa: E402

NAME = "Stremio to Apple TV"
FILE = "Stremio-to-Apple-TV.exe"  # GitHub does not keep spaces, and the update looks for this name
DATA = ("window.html", "window.css", "window.js", "phone.html", "phone.css", "phone.js", "watch.js", "shared.css", "shared.js", "icons.js", "bridge.js", "panel.js", "icon.png")  # read with base.resource
here = Path(__file__).resolve().parent
app = here / "app"
dist = here / "dist"
ENTRY = Path(os.environ.get("ENTRY") or app / "main.py")  # a test on a PC with an Apple TV starts it with a lock on the network


def make(kind, to):
    """Make the program: one file, or a folder. A folder starts faster, so that is what gets installed."""
    PyInstaller.__main__.run([
        "--noconfirm", kind, "--windowed", "--name", NAME, "--icon", str(app / "icon.ico"),
        *(word for name in DATA for word in ("--add-data", f"{app / name};.")),
        "--collect-submodules", "pyatv", "--collect-submodules", "zeroconf", "--hidden-import", "_cffi_backend", "--paths", str(app),
        "--exclude-module", "tkinter", "--exclude-module", "PIL", "--exclude-module", "setuptools",
        "--distpath", str(to), "--workpath", str(here / "build" / kind.strip("-")), "--specpath", str(here / "build"), str(ENTRY)])


def make_installer(source):
    """Turn that folder into the installer, with Inno Setup."""
    places = [os.environ.get("ISCC"), shutil.which("ISCC"), *(Path(os.environ.get(p, "")) / "Inno Setup 6" / "ISCC.exe" for p in ("ProgramFiles(x86)", "ProgramFiles"))]
    compiler = next((p for p in places if p and Path(p).exists()), None)
    if compiler is None:
        sys.exit("The installer needs Inno Setup 6: https://jrsoftware.org/isdl.php")
    subprocess.run([str(compiler), "/Qp", f"/DVersion={VERSION}", f"/DSource={source}", f"/DOut={dist}", f"/DIcon={app / 'icon.ico'}", str(here / "installer.iss")], check=True)


make("--onefile", dist)
make("--onedir", here / "build" / "folder")

# The licenses of the packages that are inside the program
texts = [f"Python {sys.version.split()[0]}\nhttps://docs.python.org/3/license.html\n"]
for package in sorted(distributions(), key=lambda d: d.metadata["Name"].lower()):
    if package.metadata["Name"].lower() in ("pip", "setuptools", "wheel", "pefile", "pywin32-ctypes", "altgraph", "pillow"):
        continue
    text = f"{package.metadata['Name']} {package.version}\n{package.metadata.get('License-Expression') or ''}\n"
    for file in package.files or []:
        if ".dist-info" in str(file) and any(word in file.name.upper() for word in ("LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS")):
            text += "\n" + Path(package.locate_file(file)).read_text("utf-8", "replace")
    texts.append(text)

program = (dist / f"{NAME}.exe").read_bytes()
(dist / FILE).write_bytes(program)
with zipfile.ZipFile(dist / "Stremio-to-Apple-TV.zip", "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr(f"{NAME}.exe", program)
    z.write(here / "README.txt", "README.txt")
    z.writestr("LICENSES.txt", ("\n" + "=" * 80 + "\n\n").join(texts))
for name in ("README.txt", "LICENSES.txt"):
    (here / "build" / "folder" / NAME / name).write_bytes(zipfile.ZipFile(dist / "Stremio-to-Apple-TV.zip").read(name))
make_installer(here / "build" / "folder" / NAME)
print(hashlib.sha256(program).hexdigest(), FILE)

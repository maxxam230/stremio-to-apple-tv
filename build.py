"""Makes the program and the download in dist/. Run it on Windows: python build.py"""
import hashlib
import sys
import zipfile
from importlib.metadata import distributions
from pathlib import Path

import PyInstaller.__main__

NAME = "Stremio to Apple TV"
FILE = "Stremio-to-Apple-TV.exe"  # GitHub does not keep spaces, and the update looks for this name
DATA = ("window.html", "window.css", "window.js", "phone.html", "phone.css", "phone.js", "shared.css", "shared.js", "icons.js", "bridge.js", "panel.js", "icon.png")  # read with base.resource
here = Path(__file__).resolve().parent
app = here / "app"
dist = here / "dist"

PyInstaller.__main__.run([
    "--noconfirm", "--onefile", "--windowed", "--name", NAME, "--icon", str(app / "icon.ico"),
    *(word for name in DATA for word in ("--add-data", f"{app / name};.")),
    "--collect-submodules", "pyatv", "--collect-submodules", "zeroconf", "--hidden-import", "_cffi_backend", "--paths", str(app),
    "--exclude-module", "tkinter", "--exclude-module", "PIL", "--exclude-module", "setuptools",
    "--distpath", str(dist), "--workpath", str(here / "build"), "--specpath", str(here / "build"), str(app / "main.py")])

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
print(hashlib.sha256(program).hexdigest(), FILE)

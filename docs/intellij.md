# Opening the project in IntelliJ IDEA

The repository is an IntelliJ project: the folders, the Python version and three run buttons are already set.

## Once

1. Install [Python 3.12](https://www.python.org/downloads/) for Windows (64-bit).
2. In IntelliJ IDEA: **Settings > Plugins > Marketplace**, install **Python Community Edition** (or **Python**, if you have it), and restart.
3. **File > New > Project from Version Control**, paste `https://github.com/maxxam230/stremio-to-apple-tv`, and press **Clone**.
4. Open the terminal in IntelliJ (Alt+F12) and run:

   ```
   py -3.12 -m venv .venv
   .venv\Scripts\python -m pip install --require-hashes --no-deps --only-binary :all: -r requirements.txt
   ```

5. **File > Project Structure > Project > SDK > Add SDK > Python SDK**, choose the existing `.venv\Scripts\python.exe` in the project folder, and name it `Python 3.12 (stremio-to-apple-tv)`. The project looks for that name.

## The run buttons

At the top right, choose one and press the green arrow:

| Name | What it does |
| --- | --- |
| **Start the app** | Runs the app from the code. Close "Stremio to Apple TV.exe" first, otherwise its window comes up instead. It uses the same settings file, so your Apple TVs are already there. |
| **All tests** | Runs every automatic test. Needs no Apple TV and no Stremio. |
| **Build the exe** | Makes the .exe, the zip and the installer in `dist`. Windows only, and it needs [Inno Setup 6](https://jrsoftware.org/isdl.php). |

Run from the code, the app never offers to install an update: there is no .exe to replace.

## Where to look first

`app/main.py` is where it starts. [architecture.md](architecture.md) describes every file and feature, and [where-to-change.md](where-to-change.md) says which file to open for which change.

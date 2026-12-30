"""Stremio's own shortcuts, only in an empty folder: the real ones on this PC are never touched."""
import only_this_pc  # noqa: F401  first: it locks the network and the settings file
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import base
import shortcuts
import stremio


@unittest.skipUnless(sys.platform == "win32", "needs Windows")
class Shortcuts(unittest.TestCase):
    really_installed = staticmethod(stremio.installed)

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.at = Path(folder.name).resolve()
        self.stremio, self.moved, self.other, self.app = (self.at / p for p in ("Stremio/stremio-shell-ng.exe", "New/stremio-shell-ng.exe", "Other/other.exe", "App/Stremio to Apple TV.exe"))
        self.menu, self.desktop, self.taskbar = (self.at / p for p in ("menu", "desktop", "taskbar"))
        for file in (self.stremio, self.moved, self.other, self.app):
            file.parent.mkdir()
            file.write_bytes(b"MZ")
        for place in (self.menu / "Sub", self.desktop, self.taskbar):
            place.mkdir(parents=True)
        self.links = [self.menu / "Stremio.lnk", self.menu / "Sub" / "Film.lnk", self.desktop / "Stremio.lnk"]
        for link in self.links:
            self.make(link, self.stremio)
        self.make(self.menu / "Other.lnk", self.other)
        self.make(self.menu / "Stremio to Apple TV.lnk", self.app)
        for change in (mock.patch.object(shortcuts, "folders", lambda: [self.menu, self.desktop]), mock.patch.object(shortcuts, "taskbar", lambda: self.taskbar),
                       mock.patch.object(stremio, "installed", lambda: self.moved), mock.patch.object(base, "CONFIG", {"tvs": []}), mock.patch.object(base, "save_config", lambda: None)):
            change.start()
            self.addCleanup(change.stop)

    def make(self, link, target):
        with shortcuts.opened(link, new=True) as l:
            l.target = target
            l.save()

    def read(self, link):
        with shortcuts.opened(link) as l:
            return l.target, l.icon

    def test_change_and_put_back(self):
        before = [link.read_bytes() for link in self.links]
        own = [(self.menu / n).read_bytes() for n in ("Other.lnk", "Stremio to Apple TV.lnk")]
        shortcuts.change(self.app)
        for link in self.links:
            self.assertEqual(self.read(link), (self.app, self.stremio))  # it keeps the picture of Stremio
        self.assertEqual([(self.menu / n).read_bytes() for n in ("Other.lnk", "Stremio to Apple TV.lnk")], own)
        shortcuts.change(self.app)  # a second time changes nothing
        shortcuts.put_back(self.app)
        self.assertEqual([link.read_bytes() for link in self.links], before)
        self.assertEqual([(self.menu / n).read_bytes() for n in ("Other.lnk", "Stremio to Apple TV.lnk")], own)

    def test_an_update_of_stremio(self):
        shortcuts.change(self.app)
        self.make(self.links[0], self.moved)  # its installer makes a new one
        new = self.links[0].read_bytes()
        shortcuts.change(self.app)
        self.assertEqual(self.read(self.links[0]), (self.app, self.moved))
        shortcuts.put_back(self.app)
        self.assertEqual(self.links[0].read_bytes(), new)

    def test_stremio_moved(self):
        shortcuts.change(self.app)
        self.stremio.unlink()
        shortcuts.put_back(self.app)
        self.assertEqual([self.read(link)[0] for link in self.links], [self.moved] * 3)

    def test_without_the_settings_file(self):
        shortcuts.change(self.app)
        base.CONFIG.clear()
        shortcuts.put_back(self.app)
        self.assertEqual([self.read(link)[0] for link in self.links], [self.stremio] * 3)
        self.assertEqual(self.read(self.menu / "Stremio to Apple TV.lnk")[0], self.app)

    def test_a_removed_one_stays_away(self):
        shortcuts.change(self.app)
        self.links[2].unlink()
        shortcuts.put_back(self.app)
        self.assertFalse(self.links[2].exists())

    def test_a_damaged_one(self):
        (self.menu / "Stremio broken.lnk").write_bytes(b"stremio")
        shortcuts.change(self.app)
        self.assertEqual(self.read(self.links[0])[0], self.app)

    def test_a_busy_one_does_not_stop_the_rest(self):
        shortcuts.change(self.app)
        save, first = shortcuts.Link.save, self.links[0]

        def busy(link):
            if link.path == first:
                raise PermissionError
            save(link)
        base.CONFIG.clear()  # so that each one has to be saved
        with mock.patch.object(shortcuts.Link, "save", busy):
            shortcuts.put_back(self.app)
        self.assertEqual([self.read(link)[0] for link in self.links], [self.app, self.stremio, self.stremio])

    def test_pinned_again_from_the_start_menu(self):
        shortcuts.change(self.app)
        pin = self.taskbar / "Stremio.lnk"
        pin.write_bytes(self.links[0].read_bytes())
        shortcuts.put_back(self.app)
        self.assertEqual(self.read(pin)[0], self.stremio)

    def test_stremio_in_an_unusual_folder(self):
        shortcuts.change(self.app)
        with mock.patch.object(stremio, "running", lambda: []), mock.patch.dict("os.environ", {"LOCALAPPDATA": "", "ProgramFiles": "", "ProgramFiles(x86)": ""}), mock.patch("winreg.QueryValue", side_effect=OSError):
            self.assertEqual(self.really_installed(), self.stremio)

    def test_pinned(self):
        self.assertFalse(shortcuts.pinned())
        self.make(self.taskbar / "Stremio.lnk", self.stremio)
        self.assertTrue(shortcuts.pinned())


if __name__ == "__main__":
    unittest.main()

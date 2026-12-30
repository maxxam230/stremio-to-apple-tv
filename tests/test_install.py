"""The installed app: how it gets there, how it updates, and what its installer asks. Nothing is really installed here."""
import only_this_pc  # noqa: F401  first: it locks the network and the settings file
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import base
import main
import manager
import shortcuts
import update
from stage import OnStage


def release(tag, *files):
    return {"tag_name": tag, "body": "New", "assets": [{"name": name, "size": 6, "digest": "sha256:" + hashlib.sha256(b"MZ new").hexdigest(),
                                                        "browser_download_url": f"{update.DOWNLOADS}{tag}/{name}"} for name in files]}


class Install(OnStage):
    async def set_up(self, installed, tag, *files):
        s = await self.set()
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.exe, self.began = Path(folder.name) / "Stremio to Apple TV.exe", []
        self.exe.write_bytes(b"MZ old")

        async def check(_session):
            return release(tag, *files)

        async def download(_session, wanted, to, _progress):
            self.link = wanted["link"]
            Path(to).write_bytes(b"MZ new")

        async def start(program, *words, **checks):
            self.began.append((Path(program).name, words, checks))
        for name, value in (("check", check), ("download", download), ("program", lambda: self.exe), ("installed", lambda: installed)):
            s.patch(update, name, value)
        s.patch(base, "save_config", lambda: None)
        s.patch(tempfile, "tempdir", folder.name)
        self.updates = s.manager.updates
        self.updates.start = start
        await self.updates.look()
        return s

    SHA = hashlib.sha256(b"MZ new").hexdigest()

    async def test_the_installed_app_updates_with_the_installer(self):
        await self.set_up(True, "v99.0.0", update.FILE, update.SETUP)
        await self.updates.install()
        self.assertTrue(self.link.endswith(update.SETUP))
        self.assertEqual(self.began, [(update.SETUP, update.QUIET, {"sha256": self.SHA})])
        self.assertEqual(self.exe.read_bytes(), b"MZ old")  # that is up to the installer

    async def test_the_single_exe_updates_as_before(self):
        await self.set_up(False, "v99.0.0", update.FILE, update.SETUP)
        self.assertIsNone(self.updates.setup)  # first the update
        await self.updates.install()
        self.assertEqual((self.began, self.exe.read_bytes()), ([(self.exe.name, (), {})], b"MZ new"))

    async def test_a_release_without_installer(self):
        await self.set_up(True, "v99.0.0", update.FILE)
        self.assertIsNone(self.updates.newer)

    async def test_the_single_exe_offers_to_install_once(self):
        s = await self.set_up(False, "v" + update.VERSION, update.FILE, update.SETUP)
        s.follower.on, s.follower.state = True, "on"
        self.assertIsNone(self.updates.newer)
        self.assertEqual((s.manager.needs_window(), self.updates.status()["setup"]), ("setup", {"asked": False}))
        await self.updates.no_setup()
        self.assertEqual((s.manager.needs_window(), self.updates.status()["setup"]), ("", {"asked": True}))
        await self.updates.install(setup=True)  # in the settings it stays possible
        self.assertEqual(self.began, [(update.SETUP, (), {"sha256": self.SHA})])
        self.assertEqual(base.CONFIG["old_exe"], str(self.exe))

    async def test_the_installed_app_offers_nothing(self):
        s = await self.set_up(True, "v" + update.VERSION, update.FILE, update.SETUP)
        self.assertEqual((self.updates.setup, self.updates.status()["old"]), (None, None))
        base.CONFIG["old_exe"] = str(self.exe)
        self.assertEqual(s.manager.status()["old"], str(self.exe))
        self.exe.unlink()
        self.assertIsNone(s.manager.status()["old"])

    async def test_a_changed_installer_never_starts(self):
        await self.set_up(True, "v99.0.0", update.SETUP)
        with mock.patch("subprocess.Popen") as began:
            with self.assertRaises(RuntimeError):
                update.restart(self.exe, *update.QUIET, sha256=self.SHA)
            began.assert_not_called()
            self.exe.write_bytes(b"MZ new")
            update.restart(self.exe, *update.QUIET, sha256=self.SHA)
            self.assertEqual(began.call_args[0][0], [str(self.exe), *update.QUIET])
            update.restart(self.exe)
            self.assertEqual(began.call_args[0][0], [str(self.exe), "--updated"])

    async def test_a_new_version_that_does_not_start(self):
        for installed, setup in ((True, False), (False, False), (False, True)):
            with self.subTest(installed=installed, setup=setup):
                s = await self.set_up(installed, "v" + (update.VERSION if setup else "99.0.0"), update.FILE, update.SETUP)
                self.updates.start = s.manager.restart
                with mock.patch("subprocess.Popen", side_effect=OSError("blocked")), self.assertRaises((OSError, RuntimeError)):
                    await self.updates.install(setup=setup)
                f = s.follower
                self.assertEqual((self.updates.progress, f.closing, s.manager.closing, s.manager.finished()), (None, False, False, False))
                f.opened, f.away = True, 0.1
                self.assertTrue(s.manager.finished())  # it still closes together with Stremio

    async def test_the_console_goes_too(self):
        s = await self.set_up(True, "v99.0.0")
        s.manager.console.stop = mock.Mock()
        await s.manager.release()
        s.manager.console.stop.assert_called_once()  # it is the same program, so the installer would wait for it

    async def test_what_the_installer_asks(self):
        s = await self.set_up(True, "v99.0.0")
        done = []
        with mock.patch.object(shortcuts, "change", lambda _: done.append("change")), mock.patch.object(shortcuts, "put_back", lambda _: done.append("back")), \
             mock.patch.object(main, "stop_open_one", lambda: done.append("stop")):
            for words, does in (([], []), (["--icon", "on"], ["stop", "change"]), (["--icon", "off"], ["stop", "back"]), (["--quit"], ["stop"]), (["--uninstall"], ["stop", "back"])):
                done.clear()
                self.assertEqual((main.for_installer(["x.exe", *words]), done), (bool(words), does))
        self.assertFalse(s.manager.finished())
        await s.manage("quit")
        self.assertTrue(s.manager.finished())

    async def test_stremios_icon(self):
        for installed, wanted, does in ((True, True, ["change"]), (True, False, ["back"]), (False, True, [])):
            s, done = await self.set_up(installed, "v99.0.0"), []
            base.CONFIG["shortcuts"] = {"x": ""}
            s.patch(manager.shortcuts, "change", lambda _: done.append("change"))
            s.patch(manager.shortcuts, "put_back", lambda _: done.append("back"))
            s.patch(manager.shortcuts, "pinned", lambda: True)
            await s.manage("icon", on=wanted)
            self.assertEqual((done, s.manager.status()["icon"], s.manager.pinned), (does, wanted if installed else None, installed and wanted))


if __name__ == "__main__":
    unittest.main()

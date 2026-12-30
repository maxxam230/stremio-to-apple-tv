"""Checks watching on a phone, with a stand-in for its page and for Stremio's converter."""
from stage import OnStage, until  # first: it locks the network and the settings file
import asyncio
import json
import unittest
from unittest import mock

import base
import links
import phone_player
from fake_phone import FakePhone

PLACE = 60_000


class OnAPhone(OnStage):
    async def open(self, **vlc):
        """Stremio, a TV that nobody picked, and a phone with its page open."""
        self.s = s = await self.set(**vlc)
        s.follower.chosen = "pc"
        s.link_stremio()
        self.phone = await FakePhone(s).open()
        return s, self.phone

    async def playing(self, start=PLACE, **vlc):
        s, phone = await self.open(**vlc)
        await phone.pick(phone.screen.id)
        s.play_in_stremio(start=start)
        await self.plays(start)
        return s, phone

    async def plays(self, near, seconds=8):
        """The phone, the window and Stremio all say that it plays, at about this place."""
        s, phone = self.s, self.phone
        await until(lambda: phone.playing and abs(phone.now() - near) < 4000, seconds, lambda: f"the phone should play {near}: {phone.task} {phone.now()}")
        await s.shows("playing", near)
        await until(lambda: s.said.get("paused") is False and not s.said["loading"] and abs(s.said["time"] - near) < 5000)

    async def waits(self, near):
        await self.s.shows("paused", near)
        await until(lambda: self.s.said.get("paused"))


class Plays(OnAPhone):
    async def test_the_usual_way(self):
        s, phone = await self.playing()
        self.assertEqual((s.vlc.count("launch"), s.vlc.count("open")), (0, 0))  # nothing on the TV
        await until(lambda: (s.message["title"], phone.status["message"]["title"]) == ("Playing on iPhone", "Playing on this phone"))
        await s.stremio("pause", value=True)
        await until(lambda: not phone.playing)
        await self.waits(PLACE)
        await s.stremio("pause", value=False)
        await self.plays(PLACE)
        for _ in range(3):  # quick presses add up
            await s.stremio("skip", by=30_000)
        await self.plays(PLACE + 90_000)
        await s.stremio("seek", to=300_000)
        await self.plays(300_000)
        self.assertEqual(len(phone.films), 1)

    async def test_the_next_episode_by_itself(self):
        s, phone = await self.playing(FakePhone.LENGTH - 3000)
        await until(lambda: s.ended == 1)
        await s.stremio("stop", id=s.number)
        s.play_in_stremio("two")
        await self.plays(1000)
        self.assertEqual((len(phone.films), s.ended), (2, 1))

    async def test_stop(self):
        s, phone = await self.playing()
        await s.stremio("stop", id=s.number)
        await until(lambda: not phone.task and not phone.playing)
        await s.shows("stopped")
        await until(lambda: any(path == "destroy" for _, path, _ in s.converted))

    async def test_a_late_word_about_the_last_video(self):
        s, phone = await self.playing(FakePhone.LENGTH - 60_000)
        old = phone.number
        s.play_in_stremio("two")
        await until(lambda: phone.task and phone.task["number"] != old)
        await phone.say(number=old, state="ended", time=FakePhone.LENGTH)
        await self.plays(1000)
        self.assertEqual(s.ended, 0)

    async def test_the_tap_that_a_browser_wants(self):
        s, phone = await self.open()
        phone.needs_tap = True
        await phone.pick(phone.screen.id)
        s.play_in_stremio(start=PLACE)
        await until(lambda: s.message["title"] == "Tap Play on iPhone" and phone.status["message"]["title"] == "Tap Play on this phone")
        phone.needs_tap = False
        await phone.follow(phone.task)
        await self.plays(PLACE)

    async def test_a_film_that_it_can_not_play(self):
        s, phone = await self.open()
        phone.can, phone.cant = ["hevc", "eac3"], 1
        await phone.pick(phone.screen.id)
        s.play_in_stremio(start=PLACE)
        await self.plays(PLACE)  # the second time, in the simplest kind
        self.assertEqual(len(phone.films), 2)
        phone.cant = 2
        s.play_in_stremio("two")
        await until(lambda: "can’t play this video" in s.message["title"])
        await s.manage("fix", what="play")
        await self.plays(0)

    async def test_a_refused_link(self):
        s, phone = await self.open()
        await phone.pick(phone.screen.id)
        with mock.patch("media.Source.RETRY", (0.1,)):
            s.play_in_stremio("refused")
            await until(lambda: s.message["title"] == "This stream doesn’t work")


class Moves(OnAPhone):
    async def test_from_the_tv_to_the_phone_and_back(self):
        s, phone = await self.open()
        await phone.pick("tv")
        s.play_in_stremio(start=PLACE)
        await s.plays(PLACE)
        await s.knows_length()
        await phone.pick(phone.screen.id)
        await self.plays(PLACE)
        await until(lambda: s.vlc.url is None)
        await phone.do("skip", by=120_000)
        await self.plays(PLACE + 120_000)
        await phone.pick("tv")
        await s.plays(PLACE + 120_000)
        await until(lambda: not phone.task)

    async def test_to_this_pc(self):
        s, phone = await self.playing()
        await s.follower.choose("pc")
        await until(lambda: not phone.task)
        self.assertEqual(s.follower.target, "pc")

    async def test_another_language_moves_along(self):
        s, phone = await self.playing()
        await s.stremio("audio", track=2)
        await self.plays(PLACE)
        await phone.pick("tv")
        await s.plays(PLACE)
        self.assertFalse(s.player.burned)  # VLC gets the track without converting


class Choices(OnAPhone):
    def question(self):
        return [q for _, path, q in self.s.converted if path == "master.m3u8"]

    async def test_languages(self):
        s, phone = await self.playing()
        self.assertIn('URI="audio0.m3u8"', (await phone.get(phone.task["video"]))[1].decode())
        await s.stremio("audio", track=2)
        await until(lambda: len(phone.films) == 2)
        await self.plays(PLACE)
        text = (await phone.get(phone.task["video"]))[1].decode()
        self.assertIn('URI="audio1.m3u8"', text)
        self.assertNotIn("audio0", text)

    async def test_subtitles_do_not_open_it_again(self):
        s, phone = await self.playing()
        self.assertEqual(phone.task["subs"], "")
        s.subs = {"id": "x", "url": f"{s.films}/s.srt", "delay": 0}
        await until(lambda: phone.task["subs"])
        first = phone.task["subs"]
        self.assertEqual((await phone.get(first))[1].decode(), "WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.000\nHello")
        s.subs = {**s.subs, "delay": 500}
        await until(lambda: phone.task["subs"] not in ("", first))
        self.assertIn(b"00:00:01.500 --> 00:00:02.500", (await phone.get(phone.task["subs"]))[1])
        self.assertEqual((await phone.get(first))[0], 404)
        await self.plays(phone.now())
        self.assertEqual(len(phone.films), 1)

    async def test_smooth_or_best(self):
        s, phone = await self.playing()
        await phone.get(phone.task["video"])
        phone.best = True
        await until(lambda: len(phone.films) == 2)
        await self.plays(PLACE)
        await phone.get(phone.task["video"])
        self.assertEqual([q["maxWidth"] for q in self.question()], ["1920", "3840"])

    async def test_smooth_or_best_stays_paused(self):
        s, phone = await self.playing()
        await phone.do("pause")
        await self.waits(PLACE)
        phone.best = True
        await until(lambda: len(phone.films) == 2)
        await asyncio.sleep(1)
        self.assertFalse(phone.playing)
        await self.waits(PLACE)

    async def test_what_it_can_play(self):
        s, phone = await self.open()
        phone.can = ["hevc", "eac3", "something&mediaURL=http://10.0.0.1/"]
        await phone.say()
        await phone.pick(phone.screen.id)
        s.play_in_stremio()
        await self.plays(0)
        await phone.get(phone.task["video"])
        q = self.question()[0]
        self.assertEqual((q.getall("videoCodecs"), q.getall("audioCodecs"), len(q.getall("mediaURL"))), (["h264", "hevc", "h265"], ["aac", "eac3"], 1))

    async def test_apple_gets_its_own_name_for_hevc(self):
        _, phone = await self.playing()
        at = phone.task["video"].rsplit("/", 1)[0]
        self.assertEqual(await phone.get(at + "/video0/init.mp4"), (200, b"..hvc1.."))
        self.assertEqual(await phone.get(at + "/video0/segment1.m4s"), (200, b"piece"))


class Gone(OnAPhone):
    def setUp(self):
        for name, value in (("HERE", 2), ("SILENT", 1)):
            change = mock.patch.object(phone_player.PhonePlayer, name, value)
            change.start()
            self.addCleanup(change.stop)

    async def test_the_screen_goes_off_and_on(self):
        s, phone = await self.playing()
        phone.sleep()
        await self.waits(PLACE)
        await until(lambda: "isn’t connected" in s.message["title"])
        self.assertEqual(s.follower.target, phone.screen.id)  # only a person picks another one
        await phone.wake()
        await self.waits(PLACE)
        await until(lambda: s.message["title"] == "Paused on iPhone")
        await phone.do("play")
        await self.plays(PLACE)
        self.assertEqual(len(phone.films), 1)

    async def test_it_never_comes_back(self):
        s, phone = await self.playing()
        phone.sleep()
        await self.waits(PLACE)
        await s.follower.choose("tv")
        await s.plays(PLACE)

    async def test_only_while_its_page_is_open(self):
        s, phone = await self.open()
        listed = lambda: [t["name"] for t in s.manager.panel()["tvs"]]
        self.assertEqual(listed(), ["TV", "iPhone"])
        phone.sleep()
        await until(lambda: listed() == ["TV"])
        await phone.say()
        self.assertEqual(listed(), ["TV", "iPhone"])
        await phone.say(bye=True)
        self.assertEqual(listed(), ["TV"])

    async def test_the_pc_was_asleep(self):
        s, phone = await self.playing()
        phone.screen.woke(3600)
        await until(lambda: not phone.playing)
        await self.waits(PLACE)


class Safe(OnAPhone):
    async def test_the_phone_never_decides_what_the_converter_hears(self):
        s, phone = await self.playing()
        at = phone.task["video"].rsplit("/", 1)[0]
        status, text = await phone.get(at + "/video0.m3u8?mediaURL=http://10.0.0.1/secret&maxWidth=9")
        self.assertEqual(status, 200)
        self.assertNotIn(b"?", text)
        self.assertNotIn(b"mediaURL", (await phone.get(phone.task["video"]))[1])
        for _, _, question in s.converted:
            self.assertEqual(question.getall("mediaURL")[0].startswith(f"http://127.0.0.1:{base.PORT}/share/") and len(question.getall("mediaURL")), 1)
            self.assertNotIn(str(s.films), question["mediaURL"])
        before = len(s.converted)
        for path in ("destroy", "burn", "source/subtitle/0.ass", "..%2Fprobe", "video0/..%2f..%2fprobe", "video0/segment1.ts", "video9.m3u8", "master.m3u8%3Fx", "video0/segment1.m4s/x"):
            self.assertIn((await phone.get(f"{at}/{path}"))[0], (403, 404), path)
        self.assertEqual(len(s.converted), before)

    async def test_only_its_own_film(self):
        s, phone = await self.playing()
        other = await FakePhone(s, "other").open()
        film = phone.task["video"]
        self.assertEqual((await phone.get(film))[0], 200)
        self.assertEqual((await other.get(film))[0], 404)
        self.assertIsNone(other.status.get("task"))
        self.assertNotIn(film, json.dumps(other.status))
        s.play_in_stremio("two")
        await until(lambda: len(phone.films) == 2)
        self.assertEqual((await phone.get(film))[0], 404)  # that was the last film

    async def test_not_another_phone(self):
        s, phone = await self.open()
        other = await FakePhone(s, "other").open()
        self.assertEqual(await phone.pick(other.screen.id), 403)
        await until(lambda: other.status and phone.status)
        self.assertEqual([t["name"] for t in s.manager.phones.status(s.manager.status(), phone.screen.id)["tvs"]], ["TV", "This phone"])
        self.assertEqual([t["name"] for t in s.manager.panel()["tvs"]], ["TV", "iPhone", "iPhone 2"])

    async def test_nonsense(self):
        s, phone = await self.playing()
        for wrong in ({"state": "dancing"}, {"time": "x"}, {"time": float("1e300")}, {"number": None}, {"can": "h264"}, {"can": [1]}, {"can": ["x"] * 99}, {"best": 1}, {"page": 5}, {"jump": True}):
            self.assertEqual(await phone.say(**wrong), 400, wrong)
        await self.plays(PLACE)

    async def test_a_phone_that_is_removed(self):
        s, phone = await self.playing()
        film = phone.task["video"]
        await s.manage("remove_phone", id=phone.screen.id)
        self.assertEqual((await phone.get(film))[0], 403)
        self.assertEqual((s.follower.target, s.follower.session), ("pc", None))
        await until(lambda: any(path == "destroy" for _, path, _ in s.converted))

    async def test_two_pages_of_the_same_phone(self):
        s, phone = await self.playing()
        second = await FakePhone(s, "two").open(phone.key)
        await until(lambda: second.playing and not phone.playing)
        await second.say(bye=True)
        for job in second.jobs:
            job.cancel()
        await until(lambda: phone.playing)

    async def test_the_laptop_wins(self):
        s, phone = await self.playing()
        await s.press("pause")
        self.assertEqual(await phone.do("play"), 409)
        await self.waits(PLACE)

    async def test_the_app_closes(self):
        s, phone = await self.playing()
        await s.manager.release()
        self.assertIsNone(phone.screen.task)


class OnThisPc(OnAPhone):
    """Stremio plays on the PC itself, and the phone is the remote for that."""

    FILM = {"time": 60_000, "duration": 600_000, "paused": False, "loading": False, "touched": 0, "track": 2,
            "tracks": [{"id": 1, "lang": "eng", "title": ""}, {"id": 2, "lang": "fra", "title": ""}]}

    async def watching(self):
        s, phone = await self.open()
        s.on_pc = dict(self.FILM)
        await until(lambda: phone.status.get("now") and phone.status["now"]["info"].get("name"))
        return s, phone

    async def test_what_the_phone_shows(self):
        s, phone = await self.watching()
        now = phone.status["now"]
        self.assertEqual((now["tv"], now["state"], now["duration"], now["info"]["name"], phone.status["target"]), ("pc", "playing", 600_000, "A film", "pc"))
        self.assertEqual((now["choices"]["track"], [t["lang"] for t in now["choices"]["audio"]]), (2, ["eng", "fra"]))
        self.assertEqual(phone.status["message"]["title"], "Playing on the PC")
        self.assertIsNone(s.manager.status()["now"])  # our own window stays about TVs and phones
        s.on_pc = None
        await until(lambda: phone.status["now"] is None)

    async def test_the_buttons(self):
        s, phone = await self.watching()
        self.assertEqual(await phone.do("pause", tv="pc"), 200)
        self.assertEqual(s.pc_did.pop(), ["pause", True])
        s.on_pc["paused"] = True
        await until(lambda: phone.status["message"]["title"] == "Paused on the PC")
        await phone.do("play", tv="pc")
        await phone.do("seek", tv="pc", to=300_000)
        await phone.do("audio", tv="pc", value=1)
        self.assertEqual(s.pc_did, [["pause", False], ["seek", 300_000], ["audio", 1]])
        await phone.do("skip", tv="pc", by=30_000)
        self.assertAlmostEqual(s.pc_did[-1][1], 330_000, delta=3000)
        self.assertEqual((s.vlc.log, phone.films), ([], []))

    async def test_the_laptop_wins(self):
        s, phone = await self.watching()
        s.on_pc["touched"] = 1
        await until(lambda: s.follower.this_pc.touched == 1)
        self.assertEqual(await phone.do("pause", tv="pc"), 409)
        self.assertEqual(s.pc_did, [])

    async def test_nothing_strange_from_the_page(self):
        s, phone = await self.watching()
        s.on_pc["time"] = "<b>"
        await until(lambda: phone.status["now"] is None)

    async def test_without_a_phone_nothing_is_asked(self):
        s = await self.set()
        s.follower.chosen = "pc"
        s.link_stremio()
        s.on_pc = dict(self.FILM)
        await asyncio.sleep(1)
        self.assertIsNone(s.follower.this_pc.video)


class FirstOfAll(OnStage):
    async def test_a_phone_before_any_tv(self):
        """After a start the app isn't on the network, so a phone can only come after someone asked for that."""
        s = await self.set()
        s.follower.chosen = "pc"
        s.link_stremio()
        self.assertEqual(s.manager.panel()["phones"], "")  # nobody has one
        phone = await FakePhone(s).open()
        phone.sleep()
        await phone.say(bye=True)
        s.manager.on_network.clear()
        joined = mock.AsyncMock()
        with mock.patch.object(s.manager, "join_network", joined):
            self.assertEqual(s.manager.panel()["phones"], "ask")
            self.assertFalse(joined.called)
            await s.stremio("phones")
        self.assertTrue(joined.called)
        self.assertEqual(s.manager.panel()["phones"], "wait")
        await phone.say()
        self.assertEqual((s.manager.panel()["phones"], [t["name"] for t in s.manager.panel()["tvs"]]), ("", ["TV", "iPhone"]))


class Names(OnAPhone):
    async def test_a_name_of_its_own(self):
        s, phone = await self.open()
        await s.manage("name_phone", id=phone.screen.id, name="  My   phone ")
        self.assertEqual((phone.screen.name, base.CONFIG["phones"][0]["name"]), ("My phone", "My phone"))
        await s.manage("name_phone", id=phone.screen.id, name="   ")
        self.assertEqual(phone.screen.name, "My phone")
        await s.manage("name_phone", id="unknown", name="x")

    async def test_only_a_phone_and_no_tv(self):
        s, phone = await self.open()
        s.manager.players.clear()
        self.assertEqual(s.manager.needs_window(), "")
        self.assertEqual(s.message["title"], "Stremio plays on this PC")
        await phone.pick(phone.screen.id)
        self.assertEqual(s.message["title"], "Ready")


class Subtitles(unittest.TestCase):
    def test_every_kind(self):
        self.assertEqual(links.webvtt("WEBVTT\n\nx"), "WEBVTT\n\nx")
        self.assertEqual(links.webvtt("1\n00:01,500 --> 00:02,000\n1,500 people"), "WEBVTT\n\n1\n00:01.500 --> 00:02.000\n1,500 people")
        ass = "[Script Info]\n[Events]\nFormat: x\nDialogue: 0,0:00:01.20,0:01:02.34,Default,,0,0,0,,{\\an8}Hello, you\\Nthere\nDialogue: 0,0:00:05.00,0:00:06.00,Default,,0,0,0,,{\\p1}"
        self.assertEqual(links.webvtt(ass), "WEBVTT\n\n00:00:01.200 --> 00:01:02.340\nHello, you\nthere\n")


if __name__ == "__main__":
    unittest.main()

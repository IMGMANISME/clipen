"""A song that sits in the footage folder is offered as music, without uploading it again."""

import subprocess
import unittest

import test_add_footage as added
import test_skill_production as fixtures

from clipen.editing.music_choices import music_choices
from clipen.editing.production_media import AgentAudioStore
from clipen.editing.workbench import footage_music, import_footage_music, music_file
from clipen.media import AssetCandidate, AssetKind, ItemStatus, MediaStream, ProbeStatus
from clipen.projects import DirectoryRole, ProjectError


@unittest.skipUnless(fixtures.shutil.which("ffmpeg"), "FFmpeg required")
class FootageMusicTests(unittest.TestCase):
    # The added-footage tests' project and footage check, without running those tests again here.
    setUp = added.AddedFootageTests.setUp
    check = added.AddedFootageTests.check
    _first = added.AddedFootageTests._first

    def song(self, name="music.mp3"):
        path = self.projects.added_footage_folder(self.project) / name
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=4", str(path)],
            check=True,
        )
        info = path.stat()
        return AssetCandidate(
            DirectoryRole.ADDED,
            name,
            AssetKind.AUDIO,
            ItemStatus.USABLE,
            None,
            info.st_size,
            info.st_mtime_ns,
            "c" * 64,
            ProbeStatus.READY,
            {"duration_seconds": "4.0"},
            (MediaStream(0, "audio", "mp3", {"start_pts": "0", "duration_ts": "192000", "time_base": "1/48000"}),),
        )

    def test_a_song_in_the_footage_folder_is_offered_and_becomes_the_projects_music(self):
        self.check(self.song())
        offered = footage_music(self.repository, self.project)
        self.assertEqual([(m["name"], m["duration_seconds"]) for m in offered], [("music.mp3", 4.0)])
        # It can be heard before it is chosen, from where it already is.
        self.assertTrue(offered[0]["media_url"].endswith(offered[0]["version_id"]))

        asset = import_footage_music(self.repository, self.project, offered[0]["version_id"])
        self.assertEqual(asset["name"], "music.mp3")
        self.assertEqual(asset["provenance"]["source"], "user_footage")
        self.assertFalse(asset["provenance"]["rights_verified"])
        store = AgentAudioStore(self.projects, self.project)
        self.assertIn(asset["asset_id"], [m["asset_id"] for m in music_choices(store)])
        # The stored copy plays for listening; the original in the footage folder is untouched.
        self.assertGreater(music_file(self.repository, self.project, asset["asset_id"]).stat().st_size, 0)
        self.assertTrue((self.projects.added_footage_folder(self.project) / "music.mp3").is_file())

    def test_a_file_not_in_the_footage_check_is_refused(self):
        self.check()
        self.assertEqual(footage_music(self.repository, self.project), [])
        with self.assertRaises(ProjectError):
            import_footage_music(self.repository, self.project, "av_" + "0" * 32)


if __name__ == "__main__":
    unittest.main()

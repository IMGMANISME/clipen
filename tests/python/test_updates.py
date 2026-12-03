import unittest
from unittest import mock

from clipen import __version__, updates

NOTES = {
    "releases": [
        {
            "version": __version__,
            "published_at": "2026-12-03T12:00:00Z",
            "summary": {"zh": "審片更順手。", "en": "Smoother review."},
            "changes": {"zh": ["拖曳時間軸，畫面跟著動。"], "en": ["Drag the timeline; the picture follows."]},
            "media": [
                {"src": "https://clipen.app/updates/media/slip.gif", "alt": {"zh": "微調", "en": "Slip"}},
                {"src": "https://elsewhere.example/tracker.gif"},
            ],
            "url": "https://clipen.app/updates/v1",
        },
        {"version": "0.0.1", "summary": "not a pair", "changes": {}},
    ]
}


def answer(url):
    return NOTES if url == updates.NOTES_URL else None


class UpdateTests(unittest.TestCase):
    def setUp(self):
        updates._cached = None

    def check(self, latest):
        fetch = mock.patch("clipen.bootstrap._latest_version", side_effect=latest)
        with fetch, mock.patch.object(updates, "_read", side_effect=answer):
            return updates.update_status()

    def test_a_newer_version_and_this_versions_notes(self):
        status = self.check(lambda: "99.0.0")
        self.assertEqual(
            (status["current"], status["latest"], status["update_available"]), (__version__, "99.0.0", True)
        )
        notes = status["notes"][__version__]
        self.assertEqual(notes["summary"]["en"], "Smoother review.")
        # Only pictures from clipen.app itself are shown.
        self.assertEqual([m["src"] for m in notes["media"]], ["https://clipen.app/updates/media/slip.gif"])
        self.assertNotIn("0.0.1", status["notes"])

    def test_the_same_version_is_not_an_update(self):
        self.assertFalse(self.check(lambda: __version__)["update_available"])

    def test_offline_says_nothing_and_asks_again_soon(self):
        def offline():
            raise OSError("offline")

        status = self.check(offline)
        self.assertEqual((status["latest"], status["update_available"]), (None, False))
        # Cached only briefly, so the reminder appears once the network is back.
        self.assertLessEqual(updates._cached[0] - updates.time.monotonic(), updates._RETRY_SECONDS)


if __name__ == "__main__":
    unittest.main()

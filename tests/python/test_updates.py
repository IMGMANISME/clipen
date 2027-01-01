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
                {"src": "https://www.clipen.app/updates/media/whats-new.gif"},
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
        self.assertEqual(
            [m["src"] for m in notes["media"]],
            ["https://clipen.app/updates/media/slip.gif", "https://www.clipen.app/updates/media/whats-new.gif"],
        )
        self.assertNotIn("0.0.1", status["notes"])

    def test_the_same_version_is_not_an_update(self):
        self.assertFalse(self.check(lambda: __version__)["update_available"])

    def test_a_test_version_is_offered_the_release_it_was_testing(self):
        with mock.patch.object(updates, "__version__", "1.1.12-rc.3"):
            self.assertTrue(self.check(lambda: "1.1.12")["update_available"])
            updates._cached = None
            self.assertFalse(self.check(lambda: "1.1.11")["update_available"])
        self.assertLess(updates._key("1.1.12-rc.3"), updates._key("1.1.12"))
        self.assertLess(updates._key("1.1.12-rc.2"), updates._key("1.1.12-rc.10"))
        self.assertLess(updates._key("1.1.12"), updates._key("1.1.13-rc.1"))

    def test_offline_says_nothing_and_asks_again_soon(self):
        def offline():
            raise OSError("offline")

        status = self.check(offline)
        self.assertEqual((status["latest"], status["update_available"]), (None, False))
        # Cached only briefly, so the reminder appears once the network is back.
        self.assertLessEqual(updates._cached[0] - updates.time.monotonic(), updates._RETRY_SECONDS)

    def test_1_1_13_came_after_the_trials_called_1_1_90_to_1_1_115_and_all_before_1_2_0(self):
        in_order = ["1.1.12", "1.1.90", "1.1.115", "1.1.13-rc.26", "1.1.13-rc.27", "1.1.13", "1.1.14", "1.2.0"]
        self.assertEqual(sorted(reversed(in_order), key=updates._key), in_order)
        with mock.patch.object(updates, "__version__", "1.1.13-rc.26"):
            for published, offered in (("1.1.12", False), ("1.1.115", False), ("1.2.0", True)):
                updates._cached = None
                self.assertIs(self.check(lambda version=published: version)["update_available"], offered, published)

    def test_a_permanent_redirect_is_followed(self):
        # clipen.app sends readers to www.clipen.app with a 308, which Python 3.10 would stop at.
        from urllib.request import Request

        handler = updates._Redirects()
        moved = handler.redirect_request(
            Request(updates.NOTES_URL), None, 308, "Permanent Redirect", {}, "https://www.clipen.app/whats-new.json"
        )
        self.assertEqual(moved.full_url, "https://www.clipen.app/whats-new.json")


if __name__ == "__main__":
    unittest.main()

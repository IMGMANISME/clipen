"""What is told and what is collected are the same: RECORDS.md names in both languages every name a record can hold and no other. That
PRIVACY.md and the app say the short of it is held by apps/web/tests/usageData.test.mjs."""

import json
import re
import unittest
from pathlib import Path

from clipen import usage_shapes
from clipen.usage_consent import PLACES
from clipen.usage_data import _built_in_destination

ROOT = Path(__file__).parents[2]
ENGLISH, CHINESE = (ROOT / "PRIVACY.md").read_text(encoding="utf-8").split("\n# ", 1)
RECORDS, RECORDS_ZH = (ROOT / "relay/RECORDS.md").read_text(encoding="utf-8").split("\n# ", 1)


def table(page, heading):
    rows = page.split(heading, 1)[1].split("\n\n", 1)[0].split("\n")[2:]
    return [re.match(r"\| (.*?) \| (.*) \|$", row).groups() for row in rows]


class ToldTests(unittest.TestCase):
    def test_every_field_is_written_down_and_no_other(self):
        fields = {*usage_shapes.HEAD, "install", "dropped", *(name for shape in usage_shapes.SHAPES.values() for name in shape)}
        for page, heading in ((RECORDS, "| Collected | What it holds |"), (RECORDS_ZH, "| 收集什麼 | 裡面有什麼 |")):
            named = {name for _, said in table(page, heading) for name in re.findall(r"`(\w+)`", said)}
            self.assertEqual(named, fields)

    def test_both_languages_have_the_same_rows_with_the_same_names(self):
        english, chinese = table(RECORDS, "| Collected | What it holds |"), table(RECORDS_ZH, "| 收集什麼 | 裡面有什麼 |")
        names = lambda rows: [set(re.findall(r"`(\w+)`", said)) for _, said in rows]
        self.assertEqual(names(english), names(chinese))

    def test_while_there_is_no_address_the_page_says_that_nothing_is_collected(self):
        none = ("This version has no place to send usage data to" in ENGLISH, "這一版還沒有地方送" in CHINESE)
        self.assertEqual(none, (not _built_in_destination()["url"],) * 2)

    def test_the_places_it_is_collected_in_are_those_the_program_goes_by(self):
        *most, last = [place.en for place in PLACES.values()]
        for page in (ENGLISH, RECORDS):
            self.assertRegex(page, f"(?i)only (?:collected )?in {', '.join(most)} and {last}")
        for page in (CHINESE, RECORDS_ZH):
            self.assertIn(f"只在{'、'.join(place.zh for place in PLACES.values())}", page)

    def test_where_it_is_kept_is_said_as_the_program_does(self):
        place = _built_in_destination()
        for page in (ENGLISH, CHINESE, RECORDS, RECORDS_ZH):
            for said in (place["name"], place["through"]):
                self.assertIn(said, page)
        self.assertIn(f"{place['name']} in {place['where']['en']}, {place['keeps']['en']}", RECORDS)
        self.assertIn(f"{place['name']}（{place['where']['zh']}），{place['keeps']['zh']}", RECORDS_ZH)

    def test_a_year_at_most_counts_the_backups_too(self):
        """Cloudflare keeps up to 30 days of what a database was, on a paid plan; 7 on a free one."""
        days = json.loads((ROOT / "relay/wrangler.json").read_text(encoding="utf-8"))["vars"]["KEEP_DAYS"]
        self.assertLessEqual(days + 30, 365)
        self.assertIn(f"after {days} days", RECORDS)
        self.assertIn(f"滿 {days} 天", RECORDS_ZH)

    def test_the_other_side_takes_the_same_kinds_with_the_same_names(self):
        text = (ROOT / "relay/src/fields.js").read_text(encoding="utf-8")
        head, kinds = text.split("export const FIELDS")
        self.assertEqual(re.findall(r"'(\w+)'", head), list(usage_shapes.HEAD))
        found = {kind: re.findall(r"'(\w+)'", names) for kind, names in re.findall(r"^  (\w+): \[(.*?)\]", kinds, re.S | re.M)}
        self.assertEqual(found, {kind: list(shape) for kind, shape in usage_shapes.SHAPES.items()})


if __name__ == "__main__":
    unittest.main()

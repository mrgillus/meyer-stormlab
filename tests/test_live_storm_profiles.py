import unittest
from scripts.live_storm_profiles import validate, extract, STEPS

class ProfileTests(unittest.TestCase):
    def test_validation(self):
        d = dict(data_date=20261201, data_time=0, end_step=12, units="K", values=[270])
        self.assertEqual(validate(d, "20261201", 12, ("K",), (180,340), 1), [270])
        for key, value in [("data_time", 600), ("end_step", 24), ("units", "C"), ("values", [float("nan")])]:
            with self.assertRaises(ValueError):
                validate(dict(d, **{key:value}), "20261201", 12, ("K",), (180,340), 1)

    def test_coverage(self):
        sources = {"t925": ("unused","TMP","925 mb",("K",),(180,340))}
        def records(date, member, lead, part):
            return str(lead), [(0, 1, ["","","","TMP","925 mb",f"{lead} hour fcst"])] if part=="b" else []
        def decode(url, rec, points):
            return dict(data_date=20261201,data_time=0,end_step=int(url),units="K",values=[270])
        args = ("20261201", ["p01"], [(38,-90)], sources)
        self.assertTrue(extract(*args, records, decode)["complete"])
        missing = extract(*args, lambda *a: ("", []), decode)
        self.assertFalse(missing["complete"])
        self.assertEqual(len(missing["errors"]), len(STEPS))

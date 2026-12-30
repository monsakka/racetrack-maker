import json
import math
import tempfile
import unittest
from pathlib import Path

import racetrack_maker as rm


def ring(n, r, start=0):
    """n map points on a circle of r metres around 0,0."""
    return [(start + i, r * math.cos(2 * math.pi * i / n) / 111_320, r * math.sin(2 * math.pi * i / n) / 110_574) for i in range(n)]


def way(points, **tags):
    return {"type": "way", "nodes": [p[0] for p in points], "geometry": [{"lon": p[1], "lat": p[2]} for p in points],
            "tags": {"highway": "raceway", **tags}}


class Tests(unittest.TestCase):
    def setUp(self):
        self.c = ring(60, 500)

    def test_circle_split_in_two_ways(self):
        pts, _ = rm.make_track({"elements": [way(self.c[:31]), way(self.c[30:] + self.c[:1])]})
        self.assertAlmostEqual(rm.length_of(pts), 2 * math.pi * 500, delta=12)

    def test_length_picks_the_layout(self):
        osm = {"elements": [way(self.c + self.c[:1]), way([self.c[0], self.c[30]])]}      # a shortcut across the circle
        short, _ = rm.make_track(osm, target=2570)
        full, _ = rm.make_track(osm, target=3140)
        self.assertAlmostEqual(rm.length_of(short), 2570, delta=40)
        self.assertAlmostEqual(rm.length_of(full), 3140, delta=20)

    def test_oneway_sets_the_direction(self):
        for one, sign in (("yes", 1), ("-1", -1)):
            p, _ = rm.make_track({"elements": [way(self.c + self.c[:1], oneway=one)]})
            area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1]))
            self.assertGreater(area * sign, 0)

    def test_even_spacing(self):
        p = rm.resample([(0, 0), (100, 0), (100, 50), (0, 50)], 5)
        self.assertEqual(len(p), 60)
        self.assertAlmostEqual(math.dist(p[1], p[2]), 5, places=6)

    def test_clear_errors(self):
        for osm in ({"elements": []}, {"elements": [way(self.c[:20])]}):
            with self.assertRaises(rm.TrackError):
                rm.make_track(osm)

    def test_road_faces_up_and_has_the_right_width(self):
        p, _ = rm.make_track({"elements": [way(self.c + self.c[:1])]})
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "road.obj"
            rm.write_obj(f, p, 12)
            rows = [r.split() for r in f.read_text().splitlines()]
            rm.write_json(Path(d) / "t.json", "x", p, 12)
            self.assertIn("OpenStreetMap", json.loads((Path(d) / "t.json").read_text())["credit"])
        v = [tuple(map(float, r[1:])) for r in rows if r[0] == "v"]
        self.assertAlmostEqual(math.dist(v[0], v[1]), 12, places=1)
        a, b, c = (v[int(t.split("/")[0]) - 1] for t in next(r for r in rows if r[0] == "f")[1:4])
        up = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])
        self.assertGreater(up, 0)


if __name__ == "__main__":
    unittest.main()

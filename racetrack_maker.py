#!/usr/bin/env python3
"""Racetrack Maker: turn a real race track from OpenStreetMap into a 3D road.

Only the Python standard library is used. Map data: (c) OpenStreetMap contributors, ODbL.
"""
import argparse
import json
import math
import sys
import urllib.parse
import urllib.request
from pathlib import Path

USER_AGENT = "racetrack-maker/0.1"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter"]
CREDIT = "Map data (c) OpenStreetMap contributors, ODbL 1.0, https://www.openstreetmap.org/copyright"
MAX_STEPS = 400_000


class TrackError(Exception):
    """A problem the user can do something about."""


# ---------------------------------------------------------------- download
def _http(url, data=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def find_place(name):
    """Return (lat, lon, full name) of the best match for a place name."""
    hits = _http(NOMINATIM + "?" + urllib.parse.urlencode({"q": name, "format": "json", "limit": 1}))
    if not hits:
        raise TrackError(f"No place found for '{name}'. Try --at LAT,LON instead.")
    return float(hits[0]["lat"]), float(hits[0]["lon"]), hits[0]["display_name"]


def download_raceways(lat, lon, radius):
    """Download every way tagged highway=raceway around a point."""
    query = f'[out:json][timeout:50];way["highway"="raceway"](around:{radius},{lat},{lon});out geom;'
    problem = None
    for url in OVERPASS:
        try:
            return _http(url, urllib.parse.urlencode({"data": query}).encode())
        except OSError as e:
            problem = e
    raise TrackError(f"The map server did not answer ({problem}). Wait a minute and try again.")


# ---------------------------------------------------------------- find the lap
def read_ways(osm):
    """Return ([(node ids, oneway)], {node id: (x, y) in metres, y = north})."""
    ways, lonlat = [], {}
    for e in osm.get("elements", []):
        tags = e.get("tags", {})
        if e.get("type") != "way" or len(e.get("nodes", [])) < 2 or tags.get("area") == "yes":
            continue
        if tags.get("sport") in ("karting", "motocross", "rc_car", "bmx"):
            continue
        for n, g in zip(e["nodes"], e["geometry"]):
            lonlat[n] = (g["lon"], g["lat"])
        nodes, one = list(e["nodes"]), tags.get("oneway")
        ways.append((nodes[::-1] if one == "-1" else nodes, one in ("yes", "true", "1", "-1")))
    if not ways:
        raise TrackError("No race track is mapped here. Try a bigger --radius.")
    lon0 = sum(p[0] for p in lonlat.values()) / len(lonlat)
    lat0 = sum(p[1] for p in lonlat.values()) / len(lonlat)
    kx, ky = 111_320 * math.cos(math.radians(lat0)), 110_574
    return ways, {n: ((lo - lon0) * kx, (la - lat0) * ky) for n, (lo, la) in lonlat.items()}


def length_of(points, closed=True):
    pairs = zip(points, points[1:] + points[:1] if closed else points[1:])
    return sum(math.dist(a, b) for a, b in pairs)


def build_sections(ways, pos):
    """Cut the ways at junctions. Return {start node: [(end node, nodes, metres, section id)]}."""
    links = {}
    for nodes, _ in ways:
        for a, b in zip(nodes, nodes[1:]):
            links.setdefault(a, set()).add(b)
            links.setdefault(b, set()).add(a)
    cuts = {n for n, near in links.items() if len(near) != 2}
    cuts |= {n for nodes, _ in ways for n in (nodes[0], nodes[-1])}
    graph, sid = {}, 0
    for nodes, oneway in ways:
        start = 0
        for i in range(1, len(nodes)):
            if nodes[i] in cuts:
                part = nodes[start:i + 1]
                m = length_of([pos[n] for n in part], closed=False)
                graph.setdefault(part[0], []).append((part[-1], part, m, sid))
                if not oneway:
                    graph.setdefault(part[-1], []).append((part[0], part[::-1], m, sid))
                sid, start = sid + 1, i
    return graph


def find_lap(graph, target=None):
    """Return the closed lap nearest to the target length, or the longest one."""
    best, best_score, steps = None, None, 0
    order = {n: i for i, n in enumerate(sorted(graph))}
    for first in order:                                  # each lap is found once, from its lowest node
        stack = [(first, [], 0.0, frozenset(), frozenset())]
        while stack and steps < MAX_STEPS:
            node, path, metres, seen, used = stack.pop()
            steps += 1
            for end, part, m, sid in graph.get(node, []):
                if sid in used or order.get(end, -1) < order[first] or end in seen:
                    continue
                total = metres + m
                if end == first:
                    score = -abs(total - target) if target else total
                    if best is None or score > best_score:
                        best, best_score = path + part[:-1], score
                elif not target or total < target * 1.3:
                    stack.append((end, path + part[:-1], total, seen | {end}, used | {sid}))
    if not best:
        raise TrackError("The mapped roads do not form a closed lap. Try a bigger --radius.")
    return best, steps >= MAX_STEPS


# ---------------------------------------------------------------- shape
def resample(points, step):
    """Points at equal distances along a closed line."""
    total = length_of(points)
    n = max(8, round(total / step))
    ring, out, i, done = points + points[:1], [], 0, 0.0
    for k in range(n):
        want = total * k / n
        while done + math.dist(ring[i], ring[i + 1]) < want:
            done += math.dist(ring[i], ring[i + 1])
            i += 1
        d = math.dist(ring[i], ring[i + 1]) or 1.0
        t = (want - done) / d
        out.append(tuple(a + (b - a) * t for a, b in zip(ring[i], ring[i + 1])))
    return out


def smooth(points, rounds):
    """Round off the corners of the map line without shrinking the track (Taubin smoothing)."""
    for _ in range(rounds):
        for f in (0.5, -0.53):
            n = len(points)
            points = [tuple(p + f * ((points[i - 1][c] + points[(i + 1) % n][c]) / 2 - p) for c, p in enumerate(points[i]))
                      for i in range(n)]
    return points


def edges(points, width):
    """Left and right edge of the road, seen in driving direction."""
    left, right, n = [], [], len(points)
    for i, (x, y) in enumerate(points):
        (ax, ay), (bx, by) = points[i - 1], points[(i + 1) % n]
        d = math.hypot(bx - ax, by - ay) or 1.0
        nx, ny = -(by - ay) / d * width / 2, (bx - ax) / d * width / 2
        left.append((x + nx, y + ny))
        right.append((x - nx, y - ny))
    return left, right


# ---------------------------------------------------------------- files
def write_json(path, name, points, width):
    data = {"name": name, "length_m": round(length_of(points), 1), "width_m": width, "credit": CREDIT,
            "axes": "x = east, y = north, metres", "centerline": [[round(x, 3), round(y, 3)] for x, y in points]}
    path.write_text(json.dumps(data), encoding="utf-8")


def write_obj(path, points, width):
    """A road mesh. In the file: x = east, y = up, z = south, as in Godot and Blender's OBJ import."""
    left, right = edges(points, width)
    out, dist, n = [f"# {CREDIT}", "o Road", "vn 0 1 0"], 0.0, len(points)
    for i in range(n + 1):
        k = i % n
        for (x, y), u in ((left[k], 0), (right[k], 1)):
            out += [f"v {x:.3f} 0 {-y:.3f}", f"vt {u} {dist / width:.4f}"]
        dist += math.dist(points[k], points[(k + 1) % n])
    for i in range(n):
        a = 2 * i + 1
        out.append("f " + " ".join(f"{v}/{v}/1" for v in (a, a + 1, a + 3, a + 2)))
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def write_curve(path, points):
    """A Godot 4 Curve3D, ready for a Path3D node."""
    nums, n = [], len(points)
    for i in range(n + 1):
        (ax, ay), (x, y), (bx, by) = points[(i - 1) % n], points[i % n], points[(i + 1) % n]
        hx, hy = (bx - ax) / 6, (by - ay) / 6
        nums += [-hx, 0, hy, hx, 0, -hy, x, 0, -y]
    vec, tilt = ", ".join(f"{v:.3f}" for v in nums), ", ".join(["0"] * (n + 1))
    path.write_text(f'; {CREDIT}\n[gd_resource type="Curve3D" format=3]\n\n[resource]\n_data = {{\n"points": PackedVector3Array({vec}),\n'
                    f'"tilts": PackedFloat32Array({tilt})\n}}\npoint_count = {n + 1}\n', encoding="utf-8")


def write_svg(path, points, width):
    xs, ys = [p[0] for p in points], [-p[1] for p in points]
    m = width * 6
    box = f"{min(xs) - m:.0f} {min(ys) - m:.0f} {max(xs) - min(xs) + 2 * m:.0f} {max(ys) - min(ys) + 2 * m:.0f}"
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{box}"><!-- {CREDIT} --><rect x="-99999" y="-99999" width="199999" '
                    f'height="199999" fill="#f4f6f8"/><polygon points="{line}" fill="none" stroke="#1b2430" stroke-width="{width * 1.8:.1f}" '
                    f'stroke-linejoin="round"/></svg>\n', encoding="utf-8")


def make_track(osm, target=None, step=5.0, rounds=3, reverse=False):
    """OpenStreetMap answer in, evenly spaced centre line out."""
    ways, pos = read_ways(osm)
    lap, cut_short = find_lap(build_sections(ways, pos), target)
    points = smooth(resample([pos[n] for n in lap], step), rounds)
    return (points[::-1] if reverse else points), cut_short


def main(argv=None):
    p = argparse.ArgumentParser(description="Turn a real race track from OpenStreetMap into a 3D road for Godot or Blender.")
    p.add_argument("place", nargs="?", help='name of the track, for example "Brands Hatch"')
    p.add_argument("--at", help="LAT,LON instead of a name")
    p.add_argument("--radius", type=int, default=2500, help="search radius in metres (default 2500)")
    p.add_argument("--length", type=float, help="official lap length in metres; picks the right layout")
    p.add_argument("--width", type=float, default=12, help="road width in metres (default 12)")
    p.add_argument("--step", type=float, default=5, help="distance between points in metres (default 5)")
    p.add_argument("--smooth", type=int, default=3, help="smoothing rounds, 0 = off (default 3)")
    p.add_argument("--reverse", action="store_true", help="turn the driving direction around")
    p.add_argument("--out", default="track", help="output folder (default: track)")
    a = p.parse_args(argv)
    if not a.place and not a.at:
        p.error("give a track name or --at LAT,LON")
    if a.width <= 0 or a.step <= 0 or a.radius <= 0:
        p.error("--width, --step and --radius must be above 0")
    try:
        if a.at:
            try:
                lat, lon = (float(v) for v in a.at.split(","))
            except ValueError:
                p.error("--at needs two numbers, for example --at 51.357,0.262")
            name = a.place or a.at
        else:
            lat, lon, name = find_place(a.place)
        print("Place:", name)
        points, cut_short = make_track(download_raceways(lat, lon, a.radius), a.length, a.step, a.smooth, a.reverse)
    except TrackError as e:
        sys.exit(str(e))
    except OSError as e:
        sys.exit(f"No connection to the map service: {e}")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "track.json", name, points, a.width)
    write_obj(out / "road.obj", points, a.width)
    write_curve(out / "track_curve.tres", points)
    write_svg(out / "preview.svg", points, a.width)
    print(f"Lap length: {length_of(points):.0f} m, {len(points)} points")
    if cut_short:
        print("Note: this place has very many roads, so not every layout was tried. Compare the lap length and preview.svg with the real track.")
    print(f"Files are in {out}. If you publish them, credit OpenStreetMap contributors (ODbL).")


if __name__ == "__main__":
    main()

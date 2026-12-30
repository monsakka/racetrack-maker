# Racetrack Maker

Type the name of a real race track and get its road as a 3D model for Godot or Blender.

<img src="example.svg" width="360" alt="Outline of a race track made by the tool">

It needs Python 3.9 or newer and an internet connection. There is nothing else to install.

## Use it

```
python racetrack_maker.py "Circuit de Spa-Francorchamps" --length 7004 --out spa
```

`--length` is the official lap length in metres. Many tracks have several layouts, and this picks the right one.

You get four files:

| File | What it is |
|---|---|
| `road.obj` | the road as a 3D model, in metres |
| `track_curve.tres` | a `Curve3D` for a `Path3D` node in Godot 4, for example for AI cars |
| `track.json` | the middle line of the road as points |
| `preview.svg` | a picture of the track |

Run `python racetrack_maker.py --help` for all options, such as road width and driving direction.

## Good to know

- The road is flat. Hills are not included yet.
- The width is the same everywhere (12 metres unless you change it).
- Laps came out about 0.5 % shorter than the official length on the two tracks measured (Brands Hatch and Spa).
- It only works where the track is mapped in OpenStreetMap as a closed lap. Always compare `preview.svg` with the real track.
- The map servers are free and shared, so please don't download many tracks in a row.

## Test it

```
python -m unittest
```

## License

The code is under the MIT license.

The map data is © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) under the ODbL. That covers the files you make and `example.svg` too. If you publish them, credit OpenStreetMap; the ODbL can also ask you to share the track data.

Made by monsakka with Claude.

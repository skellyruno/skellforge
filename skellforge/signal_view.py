"""Read-only SVG view of an explicitly supplied Skell Signal 2 IR manifest."""
import json
import re
from xml.etree.ElementTree import Element, SubElement, tostring

OPS = {"gain": 1, "soften": 1, "lowpass": 1, "highpass": 1,
       "blend": 1, "delay": 2, "envelope": 2}
MAX_BYTES = 65536


def _require(ok):
    if not ok:
        raise ValueError("Invalid Signal 2 graph manifest")


def _pairs(pairs):
    result = {}
    for k, v in pairs:
        _require(k not in result)
        result[k] = v
    return result


def render(raw: bytes) -> str:
    _require(type(raw) is bytes and len(raw) <= MAX_BYTES)
    try:
        g = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)
    except (UnicodeError, ValueError, RecursionError):
        raise ValueError("Invalid Signal 2 graph manifest") from None
    _require(type(g) is dict and g.get("schema") == "skelly-signal-ir-2")
    name, channels, stages, controls = (g.get(k) for k in ("name", "channels", "stages", "controls"))
    _require(type(name) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,31}", name))
    _require(type(channels) is int and channels in (1, 2))
    _require(type(stages) is list and 1 <= len(stages) <= 16)
    _require(type(controls) is list and 1 <= len(controls) <= 32)
    keys = []
    for c in controls:
        _require(type(c) is dict and type(c.get("key")) is str
                 and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", c["key"]))
        keys.append(c["key"])
    _require(len(set(keys)) == len(keys))
    nodes = [("INPUT", "Mono" if channels == 1 else "Stereo")]
    for s in stages:
        _require(type(s) is dict and type(s.get("op")) is str and s["op"] in OPS)
        ix = s.get("controls")
        _require(type(ix) is list and len(ix) == OPS[s["op"]]
                 and all(type(i) is int and 0 <= i < len(keys) for i in ix))
        nodes.append((s["op"].upper(), ", ".join(keys[i] for i in ix)))
    nodes.append(("OUTPUT", "Mono" if channels == 1 else "Stereo"))
    height = 84 + len(nodes) * 102
    svg = Element("svg", xmlns="http://www.w3.org/2000/svg", viewBox=f"0 0 620 {height}",
                  width="620", height=str(height), role="img")
    SubElement(svg, "title").text = "Skell Signal: " + name
    SubElement(svg, "rect", width="620", height=str(height), fill="#101412")
    def text(x, y, value, size, color):
        SubElement(svg, "text", x=str(x), y=str(y), fill=color,
                   attrib={"font-family":"monospace","font-size":str(size)}).text = value
    text(32, 34, "SKELL SIGNAL / " + name, 18, "#49ff08")
    for i, (label, detail) in enumerate(nodes):
        y = 60 + i * 102
        if i:
            SubElement(svg, "path", d=f"M310 {y-32} V{y-3} M304 {y-9} L310 {y-3} L316 {y-9}",
                       fill="none", stroke="#49ff08", attrib={"stroke-width":"2"})
        SubElement(svg, "rect", x="32", y=str(y), width="556", height="70",
                   rx="8", fill="#1d2922", stroke="#42614a")
        text(48, y+25, label, 16, "#f4f7f4")
        # Two keys can exceed one row: truncate display only, never data.
        text(48, y+48, detail if len(detail) <= 66 else detail[:63]+"...", 13, "#b3c8b8")
    return tostring(svg, encoding="unicode") + "\n"


def export(source, destination):
    with source.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    result = render(raw)
    with destination.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(result)

import json
import tempfile
import unittest
from pathlib import Path
from xml.etree.ElementTree import fromstring
from skellforge.signal_view import render, export


def graph():
    return {"schema":"skelly-signal-ir-2","name":"echo","channels":2,
            "controls":[{"key":"time"},{"key":"feedback"}],
            "stages":[{"op":"delay","controls":[0,1]}]}


class SignalViewTests(unittest.TestCase):
    def test_deterministic_svg(self):
        raw = json.dumps(graph()).encode()
        svg = render(raw)
        self.assertEqual(svg, render(raw))
        self.assertIn("DELAY", svg)
        self.assertIn("time, feedback", svg)
        self.assertEqual(fromstring(svg).tag, "{http://www.w3.org/2000/svg}svg")
        self.assertNotIn("<script", svg)

    def test_invalid_graph(self):
        for change in ({"name":"<script>"},{"channels":True},
                       {"stages":[{"op":"delay","controls":[0,99]}]},
                       {"controls":[{"key":"<svg>"}]},
                       {"stages":[{"op":[],"controls":[]}]}):
            with self.assertRaises(ValueError):
                render(json.dumps(dict(graph(), **change)).encode())
        with self.assertRaises(ValueError):
            render(b'{"schema":1,"schema":2}')
        with self.assertRaises(ValueError):
            render(b"x"*65537)

    def test_exclusive_export(self):
        with tempfile.TemporaryDirectory() as folder:
            source, dest = Path(folder)/"graph.json", Path(folder)/"view.svg"
            source.write_text(json.dumps(graph()))
            export(source, dest)
            before = dest.read_bytes()
            with self.assertRaises(FileExistsError):
                export(source, dest)
            self.assertEqual(dest.read_bytes(), before)

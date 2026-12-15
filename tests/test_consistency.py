"""Synthetic, identity-free coverage of the hip acquisition report."""
from __future__ import annotations

import json
import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from consistency import build_consistency  # noqa: E402
from nle import annotate_context  # noqa: E402
from parser import classify_events, parse_log_lines  # noqa: E402
from spec import Spec  # noqa: E402

SPEC = Spec()
LOAD = "start load plan uuid: {11111111-1111-1111-1111-111111111111}"
ENTER = "switch register hip step"
RESULT = "hip register calculate error 0.625"
START = "Oberon Application Startup  version 1.2"


def point(x, y=0, z=0, kind="dense", frame="hipmarker"):
    return f"probe2{frame} {kind} point:x:{x}, y:{y}, z:{z}"


def analyze(*messages):
    lines = []
    for msg in messages:
        thread, msg = msg if isinstance(msg, tuple) else (1, msg)
        lines.append(f"[10:00:00 +08:00] [Daily_logger] [---I---] [thread {thread}] {msg}")
    events = classify_events(parse_log_lines(lines, None), SPEC)
    annotate_context(events)
    groups = build_consistency(events)
    json.dumps(groups, allow_nan=False)
    return groups


class HipConsistencyTests(unittest.TestCase):
    def test_reenter_supplement_clear_and_recalculate(self):
        g, = analyze(START, LOAD, "probe calibration error 0.03", ENTER,
                     point(4, kind="sparse"), point(2), point(3), RESULT,
                     "clear dense", "clear sparse", point(8, kind="sparse"),
                     point(9), point(10), RESULT,
                     "switch polish hip step", ENTER, point(3), RESULT,
                     point(4), RESULT, "clear dense", "clear sparse",
                     point(12, kind="sparse"), point(8), point(9), RESULT,
                     "verify point:x:0,y:0,z:0", "cup verified point:x:9,y:0,z:0")
        self.assertEqual(g["probe"], {"line": 3, "error_mm": .03})
        self.assertEqual([r["start"] for r in g["rounds"]], [5, 11, 23])
        self.assertEqual([len(r["calculations"]) for r in g["rounds"]], [1, 3, 1])
        self.assertEqual([c["dense"] for c in g["rounds"][1]["calculations"]], [2, 3, 4])
        self.assertEqual([len(s["dense"]) for s in g["first"]["sets"]], [2, 2, 2])
        self.assertEqual([len(s["dense"]) for s in g["last"]["sets"]], [2, 4, 2])
        self.assertEqual(g["first"]["pairs"][0]["sparse_mm"], [4])
        self.assertEqual(g["first"]["pairs"][0]["matches"][2], 0)
        self.assertEqual(g["last"]["pairs"][0]["matches"][2], 2)
        self.assertEqual(g["first"]["sets"][0]["span_mm"], 1)
        self.assertEqual(g["last"]["sets"][1]["span_mm"], 7)

    def test_separate_even_when_same_uuid_reloaded(self):
        for boundary in [(LOAD,), (LOAD.replace("1", "2"),), (START, LOAD),
                         ("start operation",), ("enter poster operation page",)]:
            with self.subTest(boundary=boundary):
                groups = analyze(LOAD, ENTER, point(1), RESULT, *boundary,
                                 ENTER, point(4), RESULT)
                self.assertEqual(len(groups), 2)
                self.assertTrue(all(not g["first"]["pairs"] for g in groups))

    def test_no_context_or_unrelated_tasks(self):
        self.assertEqual(analyze(LOAD, point(1), RESULT), [])
        self.assertEqual(analyze(LOAD, ENTER, "register femur step",
                                 point(1, frame="femurmarker"), point(1, frame="ndi"),
                                 point(2), RESULT), [])
        g, = analyze(ENTER, point(1), RESULT, "clear dense", point(2), RESULT)
        self.assertFalse(g["first"]["pairs"])
        self.assertIn("方案编号", g["first"]["reason"])

    def test_clear_dense_reuses_but_does_not_compare_retained_landmarks(self):
        g, = analyze(LOAD, ENTER, point(1, kind="sparse"), point(0), RESULT,
                     "clear dense, register result reverted to coarse",
                     point(7), RESULT, "clear collected register points on unlock",
                     point(10, kind="sparse"), point(8), RESULT)
        self.assertEqual(len(g["rounds"]), 3)
        self.assertEqual(g["first"]["pairs"][0]["sparse_mm"], [None])
        self.assertEqual(g["first"]["pairs"][1]["sparse_mm"], [9])

    def test_undo_and_incomplete_tail_do_not_mutate_snapshots(self):
        g, = analyze(LOAD, ENTER, point(5, kind="sparse"), "undo sparse",
                     point(6, kind="sparse"), point("nan"), "undo dense",
                     point(2), point(3), RESULT, "undo dense", point(9), RESULT,
                     point(7), "clear dense", "clear sparse", point(42))
        self.assertEqual(len(g["rounds"]), 1)
        self.assertEqual(g["first"]["sets"][0]["dense"][-1]["xyz"][0], 3)
        self.assertEqual(g["last"]["sets"][0]["dense"][-1]["xyz"][0], 9)
        self.assertEqual(g["last"]["sets"][0]["sparse"][0]["xyz"][0], 6)
        self.assertEqual(g["notes"][-1]["line"], 17)
        self.assertIn("未纳入比较", g["notes"][-1]["text"])

    def test_bad_coordinates_do_not_shift_indices_or_produce_a_conclusion(self):
        for token in ("NaN", "Inf", "1e500", "?", ""):
            with self.subTest(token=token):
                g, = analyze(LOAD, ENTER, point(token, kind="sparse"), point(1), RESULT,
                             "clear sparse", point(2), RESULT)
                self.assertEqual(g["first"]["excluded"][0]["n"], 1)
                self.assertIn("行 3", g["first"]["excluded"][0]["reason"])
                self.assertFalse(g["first"]["pairs"])
        g, = analyze(LOAD, ENTER, point(1, frame="ndi"), RESULT, "clear dense",
                     point(3), "hip register calculate error nan")
        self.assertEqual(len(g["rounds"]), 1)
        self.assertFalse(g["first"]["sets"])
        self.assertTrue(any("无效" in n["text"] for n in g["notes"]))

    def test_zero_rotation_and_malformed_ndi_leave_marker_usable(self):
        g, = analyze(LOAD, ENTER, point(1), point(1, frame="ndi"),
                     "hipmarker2ndi NDIDATA:0,0,0,0,0,0,0",
                     point(2), point("NaN", frame="ndi"),
                     "hipmarker2ndi NDIDATA:0,0,0,1,0,0,0", point(3), RESULT)
        points = g["first"]["sets"][0]["dense"]
        self.assertEqual([p["closure_mm"] for p in points], [None] * 3)

    def test_closure_rotates_in_correct_direction_and_ignores_interleaved_threads(self):
        g, = analyze(LOAD, ENTER, point(2, 3, -1), (2, "current joint, a1:0"),
                     point(7, 22, 29, frame="ndi"),
                     "hipmarker2ndi NDIDATA:10,20,30,2,0,0,2",
                     point(1), point(10, frame="ndi"),
                     (2, "hipmarker2ndi NDIDATA:0,0,0,1,0,0,0"), RESULT)
        a, b = g["first"]["sets"][0]["dense"]
        self.assertAlmostEqual(a["closure_mm"], 0, places=12)
        self.assertEqual((a["probe_line"], a["marker_line"]), (5, 6))
        self.assertIsNone(b["closure_mm"])

    def test_same_bone_points_under_changing_ndi_pose(self):
        # The first tip stays at (2,3,0) relative to the marker while it moves
        # 100 mm and rotates about Z. The last sample reverses quaternion sign.
        def frame(local, probe, pose):
            return [point(*local), point(*probe, frame="ndi"),
                    "hipmarker2ndi NDIDATA:" + pose]

        g, = analyze(
            LOAD, ENTER,
            *frame((2, 3, 0), (2, 3, 0), "0,0,0,1,0,0,0"),
            *frame((2, 3, 0), (97, 2, 0), "100,0,0,1,0,0,1"),
            *frame((8, 4, 1), (96, 8, 1), "100,0,0,-1,0,0,-1"),
            RESULT, "clear dense",
            *frame((8, 4, 1), (12, 46, -9), "20,50,-10,0,0,0,1"),
            *frame((2, 3, 0), (18, 47, -10), "20,50,-10,0,0,0,1"),
            *frame((2, 3, 0), (42, 53, -10), "40,50,-10,1,0,0,0"),
            RESULT,
        )
        first = g["first"]
        for s in first["sets"]:
            for pt in s["dense"]:
                self.assertAlmostEqual(pt["closure_mm"], 0, places=10)
        _, move, flipped = first["sets"][0]["motion"]
        self.assertEqual(move["hip_mm"], 0)
        self.assertGreater(move["probe_mm"], 95)
        self.assertEqual(move["marker_mm"], 100)
        self.assertAlmostEqual(move["angle_deg"], 90)
        self.assertAlmostEqual(flipped["angle_deg"], 0, places=5)
        self.assertEqual(first["pairs"][0]["max_mm"], 0)
        self.assertEqual(first["pairs"][0]["matches"][1], 3)
        self.assertEqual(first["ndi_example"]["hip_mm"], 0)
        self.assertGreater(first["ndi_example"]["probe_mm"], 40)

    def test_stationary_ndi_tip_does_not_mean_stationary_bone_point(self):
        g, = analyze(LOAD, ENTER, point(9), point(9, frame="ndi"),
                     "hipmarker2ndi NDIDATA:0,0,0,1,0,0,0", RESULT, "clear dense",
                     point(-3), point(9, frame="ndi"),
                     "hipmarker2ndi NDIDATA:12,0,0,1,0,0,0", RESULT)
        self.assertEqual(g["first"]["pairs"][0]["median_mm"], 12)
        for s in g["first"]["sets"]:
            self.assertEqual(s["dense"][0]["closure_mm"], 0)

    def test_unrelated_later_pose_is_not_used_to_compensate_a_point(self):
        messages = [LOAD, ENTER, point(9), point(9, frame="ndi"),
                    "hipmarker2ndi NDIDATA:0,0,0,1,0,0,0", RESULT]
        lines = [f"[10:00:00 +08:00] [Daily_logger] [---I---] [thread 1] {m}"
                 for m in messages]
        lines[4] = lines[4].replace("10:00:00", "10:00:12")
        events = classify_events(parse_log_lines(lines, None), SPEC)
        annotate_context(events)
        g, = build_consistency(events)
        self.assertIsNone(g["first"]["sets"][0]["dense"][0]["closure_mm"])

    def test_permutation_and_non_greedy_matching(self):
        # Greedy taking 1->0 first would prevent matching -1 to any other point.
        g, = analyze(LOAD, ENTER, point(1), point(-1), RESULT, "clear dense",
                     point(0), point(2), RESULT, "clear dense", point(2), point(0), RESULT)
        p, _, q = g["first"]["pairs"]
        self.assertEqual(p["matches"][1], 2)
        self.assertEqual(q["median_mm"], 0)
        self.assertEqual(q["max_mm"], 0)
        self.assertEqual(q["ab"][0], {"index": 1, "mm": 0})
        self.assertEqual(g["first"]["triples_within_2"], 5)

    def test_repeated_points_and_unequal_sizes(self):
        g, = analyze(LOAD, ENTER, point(0), point(0), point(0, 6, 8), RESULT,
                     "clear dense", point(0), RESULT)
        p, = g["first"]["pairs"]
        self.assertEqual(p["matches"], {1: 1, 2: 1, 5: 1})
        self.assertEqual(p["median_mm"], 0)
        self.assertEqual(p["max_mm"], 10)
        self.assertEqual(len(p["ab"]), 3)
        self.assertEqual(len(p["ba"]), 1)
        self.assertIsNone(g["first"]["sets"][1]["span_mm"])

    def test_sparse_triangle_and_no_rigid_alignment(self):
        def capture(x):
            return [point(x, kind="sparse"), point(x+3, kind="sparse"),
                    point(x, 4, kind="sparse"), point(x), point(x, 2), RESULT]
        g, = analyze(LOAD, ENTER, *capture(0), "clear sparse", *capture(10))
        first = g["first"]
        self.assertEqual(first["sets"][1]["sides_mm"], [3, 4, 5])
        self.assertEqual(first["pairs"][0]["sparse_mm"], [10, 10, 10])
        self.assertEqual(first["pairs"][0]["median_mm"], 10)
        self.assertTrue(math.isfinite(first["pairs"][0]["max_mm"]))

    def test_guard_excess_points(self):
        g, = analyze(LOAD, ENTER, *[point(i) for i in range(300)], RESULT)
        self.assertFalse(g["first"]["sets"])
        self.assertIn("过多", g["first"]["excluded"][0]["reason"])

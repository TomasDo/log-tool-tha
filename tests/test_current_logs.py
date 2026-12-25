"""Identity-free snapshots of the current Oberon daily logger."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from consistency import build_consistency, _samples
from nle import build_nle
from parser import classify_events, inspect_content, parse_and_classify, parse_log_lines
from spec import Spec

SPEC = Spec()
START = "Oberon Application Startup  version 2.11.1"
A = "11111111-1111-1111-1111-111111111111"
B = "22222222-2222-2222-2222-222222222222"
LOAD = "start load plan uuid: "
SIDE = "operation side "
PROJECTION = "Xray projection unavailable while opening plan"
GRAPHICS = "图形兼容配置：已在 Qt 初始化前设置 LIBGL_DRI3_DISABLE=1，禁用 Mesa DRI3"
REG = "switch register hip step"
DENSE = "probe2hipmarker dense point:x:1, y:2, z:3"
SPARSE = DENSE.replace("dense", "sparse")
NDI = DENSE.replace("hipmarker", "ndi")
POSE = "hipmarker2ndi NDIDATA:0,0,0,1,0,0,0"
RESULT = "hip register calculate error 0.65"
UNLOCK = "clear coarse register points on unlock"
SENT = "robot command sent: index=3, udp_bytes=7, requested_bytes=7, payload=[stop]"
RECEIPT = "robot command receipt: index=3, source=Sirius; receipt does not confirm motion completion"
FUSION = "command fusion started: run=7, step=2, load=1"
ACTION = "command fusion action: 2, phase: 5"
REJECTED = "sleeve calibration rejected: rmse_mm=0.400, limit_mm=0.3, reamer2effector=[1,2]"


def line(message, time="10:00:00.012", thread=1, level="I"):
    return f"[{time} +08:00] [Daily_logger] [---{level}---] [thread {thread}] {message}"


def timeline(*messages):
    lines = [m if m.startswith("[") else line(m) for m in messages]
    events = classify_events(parse_log_lines(lines, None), SPEC)
    return events, build_nle(events, lines)


class CurrentFormat(unittest.TestCase):
    def test_seconds_and_milliseconds_preserved_for_every_view(self):
        a = line(START, "09:59:59")
        b = line(LOAD + A).replace("+08:00", "+0800")
        events, nle = timeline(a, b, "start operation", REG, DENSE, RESULT)
        self.assertEqual([e["time"] for e in events[:2]], ["09:59:59", "10:00:00.012"])
        self.assertEqual(nle["lines"][1]["raw"], b)
        self.assertEqual(nle["lines"][1]["t"], "10:00:00.012")
        self.assertEqual(nle["tracks"]["l2"][0]["t0"], "10:00:00.012")
        self.assertEqual(len(nle["summaries"]), 1)

    def test_shared_uuid_fragment_and_bad_header_are_raw_only(self):
        for lines in ([line(LOAD + A), line("operation side left"), line("start operation")],
                      [line(START, "10:00:00.123456"), line(REG, "10:00:00.123456")],
                      [line("read plan path /tmp/Oberon Application Startup")]):
            with self.subTest(lines=lines), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "test.txt"
                path.write_text("\n".join(lines))
                events, meta = parse_and_classify(path, SPEC)
                self.assertEqual(events, [])
                self.assertFalse(meta["file_quality"]["analyzable"])
                self.assertTrue(meta["file_quality"]["warnings"])
        quality = inspect_content((line(LOAD + A) + "\n" + line(REG)).encode())
        self.assertTrue(quality["analyzable"] and quality["partial"])

    def test_damaged_line_does_not_create_event(self):
        lines = [line(START), line(LOAD + A, "bad"), line("start operation")]
        self.assertTrue(inspect_content("\n".join(lines).encode())["warnings"])
        events, nle = timeline(*lines)
        self.assertFalse(nle["summaries"])
        self.assertEqual(events[1]["source"], "unmatched")

    def test_two_openings_metadata_preamble_no_leak(self):
        ev, nle = timeline(
            GRAPHICS, START, SIDE + "left", "switch cup type: 48", LOAD + A,
            "start operation", SIDE + "right", PROJECTION, "switch cup type: 52",
            "switch planviewer page", LOAD + B, "start operation",
            line("Failed to save plan B: error", level="E"),
        )
        self.assertEqual(ev[0]["session_id"], ev[1]["session_id"])
        self.assertTrue(all(e["case_id"] == A for e in ev[2:6]))
        self.assertTrue(all(e["case_id"] == B for e in ev[6:]))
        self.assertIn("48 · 左", nle["summaries"][0]["label"])
        self.assertIn("52 · 右", nle["summaries"][1]["label"])
        self.assertEqual(ev[7]["event_id"], "xray_unavailable")
        self.assertEqual(ev[-1]["event_id"], "plan_save_failed")
        self.assertEqual(ev[-1]["mark"], "anomaly")

    def test_missing_side_and_preload_target_do_not_leak(self):
        ev, nle = timeline(
            START, SIDE + "left", LOAD + A, "start operation",
            PROJECTION, "planviewer hand over,plan inclination: 40, plan anterversion: 15",
            LOAD + B, "start operation", "ras coordinate realtime anteversion:15 , inclination:40, depth:1"
        )
        self.assertEqual(ev[4]["case_id"], B)
        self.assertNotIn("左", nle["summaries"][1]["label"])
        self.assertEqual(ev[-1]["metrics"][0]["target_line"], 6)


class CurrentRegistration(unittest.TestCase):
    def test_ndi_triples_cross_millisecond_within_thread(self):
        ev, nle = timeline(START, LOAD + A, REG, "modify hip sparse point, index: 1, to(1,2,3)",
                           "modify femur sparse point, index: 1, to(1,2,3)", DENSE,
                           line("current joint", thread=2),
                           line(NDI, "10:00:00.013"), line(POSE, "10:00:00.014"), RESULT)
        self.assertEqual(len(nle["tracks"]["l3"]), 1)
        self.assertEqual(ev[3]["event_id"], "edit_hip_sparse")
        self.assertEqual(ev[4]["event_id"], "edit_femur_sparse")
        group, = build_consistency(ev)
        pt, = group["first"]["sets"][0]["dense"]
        self.assertEqual((pt["line"], pt["probe_line"], pt["marker_line"]), (6, 8, 9))
        self.assertEqual(pt["closure_mm"], 0)

    def test_ndi_never_crosses_thread_order_or_clear(self):
        for mid in [(line(NDI, thread=2),), (NDI, "current joint"),
                    (NDI, UNLOCK), (line(NDI, "10:00:00.013"),)]:
            ev, _ = timeline(LOAD + A, REG, DENSE, *mid, POSE, RESULT)
            paired = [p for kind, p in _samples(ev) if kind == "dense"]
            self.assertIsNone(paired[0]["closure_mm"])

    def test_unlock_preserves_dense_points_and_prior_result(self):
        ev, nle = timeline(LOAD + A, REG, SPARSE, DENSE, RESULT, UNLOCK)
        sp = nle["tracks"]["l2"][0]
        self.assertIn("保留", sp["result_state"])
        self.assertEqual(sp["errors"][0]["value"], .65)
        ev, nle = timeline(LOAD + A, REG, SPARSE, DENSE, RESULT, UNLOCK, RESULT,
                           SPARSE, DENSE, RESULT, "clear dense", DENSE, RESULT)
        g, = build_consistency(ev)
        self.assertEqual(len(g["rounds"]), 2)
        self.assertEqual([(c["sparse"], c["dense"]) for c in g["rounds"][0]["calculations"]],
                         [(1, 1), (0, 1), (1, 2)])
        self.assertEqual(len(g["first"]["sets"][0]["sparse"]), 1)
        self.assertEqual(len(g["last"]["sets"][0]["dense"]), 2)

    def test_unlock_without_dense_points_clears_coarse_result(self):
        _, nle = timeline(LOAD + A, REG, SPARSE, RESULT, UNLOCK)
        sp = nle["tracks"]["l2"][0]
        self.assertNotIn("errors", sp)
        self.assertIn("清空粗点", sp["result_state"])


class CurrentDeviceMessages(unittest.TestCase):
    def test_all_current_warning_templates_have_distinct_reason(self):
        warnings = [
            "command fusion stopped: manual",
            "command fusion: unexpected robot motion status UNKNOWN",
            "fusion hold skipped: invalid TCP pose; proceeding with stopMotion",
            "fusion line recovery: run=1, reason=test",
            "fusion stop timeout: run=1, elapsed_ms=200, attempts=2, motion=1, hard_pressed=1; cancelling automatic resume",
            "fusion warning: run=1, phase=1, reason=test",
            "gravity protocol rejected: seq=8, received_ms=9, reason=invalid, field=1, fields=1, expected_min=2, rejected_total=2, raw_first_512=[error]",
            "pure guider calibration aborted: effector install direction reversed",
            "robot command UDP write failed: index=2, error=test",
            "robot protocol rejected: missing separator or payload, raw_first_512=[test]",
            "robot reply rejected: invalid integer, raw_first_512=[test]",
            "robot reply rejected: missing fields, expected_min=3, raw_first_512=[test]",
            "robot status rejected: invalid integer, field=1, raw_first_512=[test]",
            "robot status rejected: missing fields, expected_min=3, raw_first_512=[test]",
            "sleeve calibration rejected: JT00101V1_L, angle_error_deg=1, limit_deg=0.5, rmse_mm=0.04, reamer2effector=[1]",
            "sleeve calibration rejected: effector side changed during collection",
            "sleeve calibration rejected: no valid samples",
            "sleeve calibration rejected: non-finite result or RMSE",
            REJECTED,
            "图形兼容配置：设置 LIBGL_DRI3_DISABLE=1 失败，双屏镜像刷新兼容配置未生效。",
            PROJECTION,
        ]
        ev, nle = timeline(*(line(msg, level="W") for msg in warnings))
        self.assertEqual(len(nle["tracks"]["device"]), len(warnings) - 2)
        self.assertTrue(all(e["source"] == "structured" and e["timeline"] == "show" for e in ev))
        self.assertEqual(len(set(e["event_id"] for e in ev)), len(warnings))
        self.assertEqual(ev[4]["mark"], "anomaly")
        self.assertEqual(ev[6]["trace"]["fields"]["rejected_total"], "2")
        self.assertEqual(ev[14]["trace"]["fields"]["angle_error_deg"], "1")

    def test_fusion_state_messages_and_unambiguous_run_scope(self):
        messages = [
            "command fusion enabled: 1", FUSION,
            "fusion input: run=7, source=key, key=1, pedal=0, phase=Waiting, motion=0",
            "fusion input: run=7, source=pedal, key=0, pedal=1, phase=Starting, motion=1",
            "fusion transition: run=7, from=Waiting, to=Starting, motion=1",
            "fusion transition: run=7, from=Starting, to=Active, feedback_seq=42",
            ACTION, "fusion torque gate: step=1, polish_safe=1",
            "fusion tracking changed: run=7, valid=1, phase=Active",
            "fusion tracking warning: run=7, visible=1, tracking=0",
            "fusion manual load requested: run=7, target=1",
            "fusion load sent: run=7, target=1, sent_ms=5, fence=6",
            "fusion load acknowledged: run=7, selection=1, seq=8",
            "fusion line dispatch: step=1, command=fixLine",
            "fusion line dispatched: fixed_motion=1, follow_active=0",
            "fusion hold current TCP before stop: command=[1]",
            "fusion stop sent: run=7, attempt=1, sent_ms=9, fence=10",
            "fusion stop waiting: run=7, elapsed_ms=1, attempts=1",
            "fusion stop confirmed: run=7, elapsed_ms=2, attempts=1",
            "command fusion finished, hip step: 1",
        ]
        ev, _ = timeline(*messages, ACTION, FUSION, LOAD + B, ACTION)
        self.assertTrue(all(e["source"] == "structured" for e in ev[:len(messages)]))
        self.assertTrue(all(e["trace"]["run"] == "7" for e in ev[1:len(messages)]))
        self.assertEqual(ev[3]["trace"]["fields"]["source"], "pedal")
        self.assertTrue(ev[6]["trace"]["inferred_run"])
        self.assertEqual(ev[6]["trace"]["previous_run"], 6)
        self.assertEqual(ev[6]["trace"]["next_run"], 8)
        self.assertNotIn("run", ev[-4]["trace"])
        self.assertNotIn("previous_run", ev[-3]["trace"])
        self.assertNotIn("run", ev[-1]["trace"])

    def test_command_index_link_boundaries_and_payload_shield(self):
        payload = SENT.replace("[stop]", "[record torque, operation side left, index=9, start operation]")
        ev, nle = timeline(START, LOAD + A, payload, "start operation", RECEIPT,
                           SENT, LOAD + B, RECEIPT, SENT, "robot command UDP write failed: index=3, error=test")
        self.assertEqual(ev[2]["event_id"], "command_sent")
        self.assertEqual(ev[2]["trace"]["index"], "3")
        self.assertEqual(ev[2]["trace"]["fields"]["udp_bytes"], "7")
        self.assertEqual(ev[2]["trace"]["next_index"], 5)
        self.assertEqual(ev[4]["trace"]["previous_index"], 3)
        self.assertIn("不代表运动完成", ev[4]["notes"])
        self.assertNotIn("previous_index", ev[7]["trace"])
        self.assertEqual(ev[-2]["trace"]["next_index"], 10)
        self.assertNotIn("左", nle["summaries"][0]["label"])
        ev, _ = timeline(SENT, SENT, RECEIPT)
        self.assertTrue(ev[-1]["trace"]["ambiguous_index"])
        self.assertNotIn("previous_index", ev[-1]["trace"])

    def test_rejection_overrides_track_result_without_threshold_change(self):
        ev, nle = timeline(START, "enter device prepare page", "probe calibration error 0.2",
                           "effector calibration error 0.4", line(REJECTED, level="W"))
        error = ev[-2]
        self.assertEqual((error["mark"], error["value_mm"], error["threshold"]), ("key", .4, 1.0))
        self.assertEqual(error["trace"]["rejection_line"], 5)
        self.assertEqual(ev[-1]["trace"]["fields"]["limit_mm"], "0.3")
        self.assertEqual(ev[-1]["mark"], "anomaly")
        sp = nle["tracks"]["l1"][0]
        self.assertIn("拒绝", sp["result_state"])
        self.assertEqual([e["label"] for e in sp["errors"]], ["探针"])

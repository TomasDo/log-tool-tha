"""Index actual Oberon command and fusion records without inferring outcomes."""

from __future__ import annotations

import re

# Ignore untrusted sent payloads, rejected raw bytes and matrix dumps.
FIELD = re.compile(r"(?:^|,\s*)([a-z_]+)=([^,;]+)")
COMMANDS = {"command_sent", "command_write_failed", "command_receipt"}
BOUNDARY = {
    "startup", "exit", "crash", "operation_side", "plan_load",
    "graphics_configured", "graphics_config_failed", "page_postop", "xray_unavailable",
}


def _fields(message: str) -> dict:
    body = message.partition(":")[2].strip().partition("[")[0]
    fields = {k: v.strip() for k, v in FIELD.findall(body)}
    if message.startswith("command fusion action:"):
        action, _, phase = body.partition(", phase:")
        fields.update(action=action.strip(), phase=phase.strip())
    elif message.startswith("command fusion stopped:"):
        fields["reason"] = body
    return fields


def _link(previous: dict, current: dict, kind: str) -> None:
    """Use log line numbers, never nested references to the events themselves."""
    previous["trace"][f"next_{kind}"] = current["line"]
    current["trace"][f"previous_{kind}"] = previous["line"]


def annotate_trace(events: list[dict]) -> None:
    active_run = None
    runs = {}
    sends = {}
    errors = {}
    for ev in events:
        eid = ev["event_id"]
        if eid in BOUNDARY:
            sends.clear()
        # Some requests are sent just before "start operation" and receive
        # their reply just after, within the same session and plan.
        if eid in BOUNDARY or eid == "operation_start":
            active_run = None
            runs.clear()
            errors.clear()
        if ev["track"] == "l1" or eid in ("prepare_step", "effector_side"):
            errors.clear()
        thread = ev["thread"]
        if eid in ("effector_error", "effector_error_invalid"):
            errors[thread] = ev
        if ev["source"] != "structured":
            continue
        fields = _fields(ev["message"])
        trace = {}
        if fields:
            trace["fields"] = fields
        if eid.startswith("sleeve_rejected_") or eid == "pure_guider_reversed":
            previous = errors.pop(thread, None)
            if previous:
                previous["trace"] = {"rejection_line": ev["line"]}
                previous["notes"] = f"行 {ev['line']} 记录{ev['step']}，本次误差不能作为标定通过证据"
                trace["error_line"] = previous["line"]
        if eid.startswith("fusion_") and eid != "fusion_enabled":
            run = fields.get("run")
            if eid == "fusion_started":
                active_run = run
                runs.pop(run, None)
            elif run is not None and run != active_run:
                # A different explicit run makes unnumbered actions ambiguous.
                active_run = None
            if run is None and active_run is not None:
                run = active_run
                trace["inferred_run"] = True
            if run is not None:
                trace["run"] = run
                ev["trace"] = trace
                if run in runs:
                    _link(runs[run], ev, "run")
                runs[run] = ev
            if eid in ("fusion_stopped", "fusion_finished"):
                active_run = None
                runs.pop(run, None)
        if eid in COMMANDS and "index" in fields:
            index = fields["index"]
            trace["index"] = index
            ev["trace"] = trace
            if eid == "command_sent":
                # An index reused before the previous reply is ambiguous.
                sends[index] = ev if index not in sends else None
            elif index in sends:
                previous = sends.pop(index)
                if previous is not None:
                    _link(previous, ev, "index")
                else:
                    trace["ambiguous_index"] = True
        if trace:
            ev["trace"] = trace

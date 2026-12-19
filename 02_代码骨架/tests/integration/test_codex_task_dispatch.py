"""Exercise the actual daily entrances without authorizing production."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from test_codex_order_product_query import ROOT, CONFIG, PIN, LINES, request
from test_codex_work_orders import invoke as create_order
from test_codex_order_style import bind, CATALOG, CATALOG_PIN
from ecommerce_visual.entrypoints.codex_task_dispatch import prepare_codex_task_assets, dispatch_codex_order
from ecommerce_visual.entrypoints.codex_order_receipts import summarize_codex_order_receipts
from ecommerce_visual.entrypoints.codex_daily_assets import load_daily_dispatcher
from ecommerce_visual.entrypoints.carousel_imagegen_handoff import freeze_carousel_imagegen_plan
from ecommerce_visual.production.candidates.mcs_identity import TaskIdentity


CATALOGS = {
    "style": dict(path=str(CATALOG), sha256=CATALOG_PIN),
    "photo": dict(path=str(ROOT / "01_项目骨架/02_产品素材库/catalog.product-assets.r03.json"),
                  sha256="9946f81c0f24588479a79913ba85056845db307da25cdd8596ad2993d0b4acc5"),
    "template": dict(path=str(ROOT / "01_项目骨架/05_模板资源库/catalog.templates.r03.json"),
                     sha256="b3f7edd84f28b4cd35beabcce59c3dc76e44deeb9b2b336430ca0470cefb595a"),
}
CANVAS = dict(width=800, height=800, view_box=[0, 0, 800, 800])


def paths(order, style, root):
    order_path = root / (order["order_id"] + ".json")
    style_path = root / ("STYLE-" + style["record_sha256"] + ".json")
    return dict(order_path=order_path, order_sha256=sha256(order_path.read_bytes()).hexdigest(),
                style_path=style_path, style_sha256=sha256(style_path.read_bytes()).hexdigest())


def make_packets(order, style, pins, selected_lines=None, selected_runs=None):
    packets = {}
    for child in order["child_orders"]:
        line = child["order"]["production_line"]
        if selected_lines is not None and line not in selected_lines:
            continue
        identities = [TaskIdentity(**task["identity"]) for task in child["tasks"]]
        files, carousel_plan = {}, {}
        for identity in identities:
            if selected_runs is not None and identity.run_id not in selected_runs:
                continue
            kind = {"MAIN": "MAIN", "CAROUSEL": "STRUCTURE_MATERIAL_COLOR", "SKU":
                    "SKU_SINGLE" if identity.slot == "SKU-01" else "SKU_PAIR"}[line]
            # Existing catalog photos/templates are checked; a missing role is
            # deliberately retained in the actual PC03 preflight result.
            start = prepare_codex_task_assets(**pins, run_id=identity.run_id, config_path=CONFIG,
                config_sha256=PIN, catalogs=CATALOGS, visual_plan=dict(image_set_id=None,
                requirements=dict(PHOTO={}, TEMPLATE=dict(canvas_ratio=CANVAS))),
                visual_rule_plan=None, task_type=kind)
            packet = dict(pc03_host_path=start["pc03_host_path"], pc03_host_sha256=start["pc03_host_sha256"])
            dispatcher, selection = load_daily_dispatcher(**packet)
            roles = selection.read()["visual"]["roles"]
            chosen = roles["STYLE"]["reference"]
            selected_files = {chosen["asset_id"]: roles["STYLE"]["evidence"]["file_path"]}
            photos = roles.get("PHOTO", {}).get("evidence", [])
            selected_files.update({photo["asset_id"]: photo["file_path"] for photo in photos})
            if line == "CAROUSEL":
                files.update(selected_files)
                carousel_plan[identity.slot] = dict(focus="Offline preflight", prompt="Offline test only",
                    reference_ids=list(selected_files))
                packet.update(files=files)
            elif line == "SKU":
                photo = Path(photos[0]["file_path"]).read_bytes() if photos else b""
                packet.update(owner_facts=None, templates=None, canvas_ratio=CANVAS, photo_bytes=photo,
                              photo_sha256=sha256(photo).hexdigest(), render=None, compiled_result=None)
            else:
                # Deliberately test-only compiled shape. The current real PC03
                # must reject it; no trusted approval or render callback exists.
                prompt = "Offline preflight fixture only"
                refs = [dict(asset_id=chosen["asset_id"], role="light", inherit=["tone"], sha256=chosen["sha256"])]
                refs.extend(dict(asset_id=photo["asset_id"], role="product", inherit=["structure"], sha256=photo["sha256"])
                            for photo in photos[:1])
                compiled = dict(task=dict(product_id=identity.product_id, task_id=identity.task_id,
                    production_line="MAIN", image_slot_id=identity.slot, width=800, height=800),
                    evidence=dict(run_id=identity.run_id), final_prompt=prompt, prompt_fingerprint=sha256(prompt.encode()).hexdigest(),
                    module_outputs=dict(M07=dict(parameters=style["color_style"]["palette"],
                    style=dict(style_source=chosen["asset_id"], style_version=chosen["version"]))),
                    native=dict(compile_status="PASS", compiled_prompt=prompt,
                        compiled_prompt_sha256=sha256(prompt.encode()).hexdigest(),
                        slot_inputs={"SLOT-TEST": {"exchange": {"sku_ids": []}}}),
                    reference_rules=refs)
                packet.update(request=dict(identity=identity.to_dict(), compiled=compiled, files=selected_files),
                    host_path=start["pc01_host_path"], host_sha256=start["pc01_host_sha256"],
                    approval_path=Path(pins["order_path"]).parent / "unavailable.json", approval_sha256="0" * 64)
            packets[identity.run_id] = packet
        if line == "CAROUSEL":
            ref = style["color_style"]["style_reference"]
            batch = freeze_carousel_imagegen_plan(product_id="HX57", identities=identities, plan=carousel_plan,
                files=files, style_reference=ref, style_file_id=ref["asset_id"], color_style=style["color_style"])
            for identity in identities:
                packets[identity.run_id]["batch"] = batch
    return packets


def exercise(root, lines):
    order = create_order(request("HX57", lines), root)
    style = bind(order, root)
    pins = paths(order, style, root)
    packets = make_packets(order, style, pins)
    result = dispatch_codex_order(**pins, native_inputs_by_run=packets)
    return order, style, pins, packets, result


class CodexDispatchTests(unittest.TestCase):
    def test_real_daily_entrances_independent_and_joint(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            # Complete intake/style binding first. All orders share one
            # workspace, then bounded independent native work units run.
            groups = [(line,) for line in LINES] + [LINES]

            def prepare(lines):
                order = create_order(request("HX57", lines), root)
                style = bind(order, root)
                return order, paths(order, style, root)

            with ThreadPoolExecutor(max_workers=2) as executor:
                prepared = list(executor.map(prepare, groups))
            jobs = []
            for order, pins in prepared:
                for child in order["child_orders"]:
                    line = child["order"]["production_line"]
                    if line == "SKU":
                        jobs.extend((order, pins, line, task["identity"]["run_id"]) for task in child["tasks"])
                    else:
                        jobs.append((order, pins, line, None))

            def run(job):
                order, pins, line, run_id = job
                command = [sys.executable, str(Path(__file__).resolve()), "--bound-worker",
                           str(pins["order_path"]), str(pins["style_path"]), line]
                if run_id is not None:
                    command.append(run_id)
                complete = subprocess.run(command, capture_output=True, text=True, timeout=180, check=True)
                report = json.loads(complete.stdout)
                print(f"Finished {'joint' if len(order['child_orders']) > 1 else 'standalone'} {line}: "
                      f"{[row['status'] for child in report['child_orders'] if child['production_line'] == line for row in child['tasks']]}",
                      flush=True)
                return report
            with ThreadPoolExecutor(max_workers=2) as executor:
                reports = list(executor.map(run, jobs))
            for (order, _, line, run_id), report in zip(jobs, reports, strict=True):
                expected_lines = [child["order"]["production_line"] for child in order["child_orders"]]
                self.assertEqual([child["production_line"] for child in report["child_orders"]], expected_lines)
                for child in report["child_orders"]:
                    self.assertTrue(child["tasks"])
                    for row in child["tasks"]:
                        with self.subTest(line=line, row=row):
                            if child["production_line"] == line and (run_id is None or row["identity"]["run_id"] == run_id):
                                self.assertEqual(row["status"], "BLOCKED", row)
                                self.assertTrue(row["native_block"], row)
                                self.assertTrue(row["receipt_saved"], row)
                            else:
                                self.assertEqual(row["status"], "WAITING_NATIVE_INPUTS", row)

            # Summarize from the original parent files after every process
            # finishes; per-process receipts are never combined by hand.
            all_runs = []
            for order, pins in prepared:
                summary = summarize_codex_order_receipts(**pins)
                original = [task["identity"] for child in order["child_orders"] for task in child["tasks"]]
                actual = [task["identity"] for child in summary["child_orders"] for task in child["tasks"]]
                self.assertEqual(actual, original)
                self.assertEqual(summary["counts"], {"BLOCKED": len(original)})
                all_runs.extend(row["identity"]["run_id"] for child in summary["child_orders"] for row in child["tasks"])
            self.assertEqual(len(all_runs), 14)
            self.assertEqual(len(set(all_runs)), 14)

    def test_cross_run_and_reserved_run_are_not_executed(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            order = create_order(request("HX57", ("SKU",)), root)
            style = bind(order, root)
            pins = paths(order, style, root)
            packets = make_packets(order, style, pins)
            first, second = list(packets)
            with patch("ecommerce_visual.entrypoints.codex_task_dispatch._call_native") as native:
                result = dispatch_codex_order(**pins, native_inputs_by_run={first: packets[second]})
                self.assertEqual(result["child_orders"][0]["tasks"][0]["error"]["code"], "CODEX_DISPATCH_RUN_MISMATCH")
                native.assert_not_called()
            identity = order["child_orders"][0]["tasks"][0]["identity"]
            with patch("ecommerce_visual.entrypoints.codex_task_dispatch._call_native", side_effect=RuntimeError("uncertain outcome")) as native:
                result = dispatch_codex_order(**pins, native_inputs_by_run={first: packets[first]})
                self.assertEqual(result["child_orders"][0]["tasks"][0]["status"], "RECONCILIATION_REQUIRED")
                again = dispatch_codex_order(**pins, native_inputs_by_run={first: packets[first]})
                self.assertEqual(again["child_orders"][0]["tasks"][0]["error"]["code"], "CODEX_DISPATCH_RUN_RESERVED")
                native.assert_called_once()
                self.assertEqual(again["child_orders"][0]["tasks"][0]["identity"], identity)

            entered, release = Event(), Event()

            def active_call(*args):
                entered.set()
                if not release.wait(timeout=15):
                    raise RuntimeError("Test reservation did not release")
                return dict(status="RENDERED_LOCAL_REVIEW", receipt=dict(
                    identity=identity, frozen_sha256="0" * 64))  # deliberately the wrong Run

            with patch("ecommerce_visual.entrypoints.codex_task_dispatch._call_native", side_effect=active_call) as native:
                with ThreadPoolExecutor(max_workers=2) as executor:
                    pending = executor.submit(dispatch_codex_order, **pins, native_inputs_by_run={second: packets[second]})
                    try:
                        self.assertTrue(entered.wait(timeout=15))
                        competing = dispatch_codex_order(**pins, native_inputs_by_run={second: packets[second]})
                        self.assertEqual(competing["child_orders"][0]["tasks"][1]["error"]["code"], "CODEX_DISPATCH_RUN_RESERVED")
                    finally:
                        release.set()
                    mismatched = pending.result(timeout=15)
                self.assertEqual(mismatched["child_orders"][0]["tasks"][1]["error"]["code"], "CODEX_DISPATCH_RETURN_MISMATCH")
                native.assert_called_once()


def print_report(result, pins):
    summary = summarize_codex_order_receipts(**pins)
    print(json.dumps(dict(child_orders=[dict(production_line=child["production_line"], tasks=[
            dict(status=row["status"], identity=row["identity"], native_block="native_result" in row, receipt_saved="dispatch_receipt" in row,
                 error=row.get("error")) for row in child["tasks"]])
            for child in result["child_orders"]], summary=summary), ensure_ascii=True))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        _, _, pins, _, result = exercise(Path(sys.argv[2]), tuple(sys.argv[3:]))
        print_report(result, pins)
    elif len(sys.argv) > 1 and sys.argv[1] == "--bound-worker":
        order_path, style_path = Path(sys.argv[2]), Path(sys.argv[3])
        order, style = json.loads(order_path.read_bytes()), json.loads(style_path.read_bytes())
        pins = paths(order, style, order_path.parent)
        packets = make_packets(order, style, pins, (sys.argv[4],), (sys.argv[5],) if len(sys.argv) > 5 else None)
        print_report(dispatch_codex_order(**pins, native_inputs_by_run=packets), pins)
    else:
        unittest.main()

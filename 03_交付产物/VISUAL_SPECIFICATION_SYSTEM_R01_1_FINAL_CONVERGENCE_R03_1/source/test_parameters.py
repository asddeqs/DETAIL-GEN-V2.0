"""Synthetic input only. Historical declarations are read from the untouched delivery."""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from zipfile import ZipFile

import param_rules as pr

ARCHIVE = Path(__file__).parent / "history" / "R01.zip"


def historical(member):
    with ZipFile(ARCHIVE) as z:
        return json.loads(z.read(member))


def entry(p, value, unit=None, target="PRODUCT", light=None, basis=None):
    return dict(path=p, target=target, value=value, unit=unit, light_id=light, basis_ref=basis)


def document(*instructions):
    return dict(instructions=list(instructions), task_id="SIM", record_id="R1",
                audit_note="", memo="", unused_defaults={})


def record(path):
    value, unit = pr.sample(path)
    return dict(path=path, value=value, unit=unit, evidence_status="DECLARED",
                applicable=True, confirmed=True)


class DefinitionTests(unittest.TestCase):
    def test_VP01_same_60_paths(self):
        origin = historical("design/parameters.json")["definitions"]
        self.assertEqual(len(pr.RULES), 60)
        self.assertEqual(set(pr.RULES), set(origin))
        for p, source in origin.items():
            row = pr.RULES[p]
            self.assertEqual(row["parameter_id"], source["parameter_id"])
            self.assertEqual(row["unit"], source["example_units"])
            self.assertEqual(row["parameter_name"], source["description"])

    def test_VP01_missing_na_pending(self):
        self.assertFalse(pr.check_input(None, required=False))
        with self.assertRaisesRegex(ValueError, "MISSING"):
            pr.check_input(None, required=True)
        d = record("lighting.rim_light_direction")
        d.update(applicable=False, value=None, unit=None, confirmed=False,
                 evidence_status="UNSPECIFIED")
        self.assertFalse(pr.check_input(d, required=False, rim_enabled=False))
        with self.assertRaises(ValueError):
            pr.check_input(d, required=False, rim_enabled=True)
        d = record("camera.iso")
        d.update(confirmed=False)
        self.assertFalse(pr.check_input(d, required=False))
        with self.assertRaisesRegex(ValueError, "PENDING"):
            pr.check_input(d, required=True)
        d.update(value=None, evidence_status="UNSPECIFIED")
        self.assertFalse(pr.check_input(d, required=False))

    def test_VP01_source_and_protection_limits(self):
        for path, row in pr.RULES.items():
            self.assertEqual("OBSERVED" in row["evidence_status"], path in pr._OBSERVABLE, path)
            if path not in pr._OBSERVABLE:
                with self.assertRaises(ValueError):
                    pr.check_input(dict(record(path), evidence_status="OBSERVED"), required=True)
        for path in ("composition.text_safe_area", "color.color_protection"):
            self.assertEqual(pr.RULES[path]["evidence_status"], ["DECLARED", "UNSPECIFIED"])
        for path in ("color.color_protection", "material_presentation.material_type"):
            self.assertEqual(pr.RULES[path]["constraint_level"], ["HARD"])
            self.assertEqual(pr.RULES[path]["modification_permission"], "READ_ONLY_FACT")
        for path in ("lighting.key_light_intensity", "camera.camera_angle"):
            d = dict(record(path), evidence_status="OBSERVED")
            if path.startswith("lighting."):
                d.update(unit="lx")
            with self.assertRaises(ValueError):
                pr.check_input(d, required=True)

    def test_VP01_lexical_counterexamples(self):
        for key, value, unit in [
            ("camera.shutter_speed", "1/0", "s"), ("camera.shutter_speed", "0/5", "s"),
            ("camera.shutter_speed", "1.0s", "s"), ("camera.aperture", "f/0", None),
            ("camera.aperture", "1.8", None), ("composition.aspect_ratio", "0:0", None),
            ("lighting.rim_light_enabled", "false", None), ("camera.iso", True, None),
            ("color.color_temperature", False, "K"), ("camera.focal_length", "35 mm", "mm"),
            ("camera.focal_length", 35, "MM"), ("camera.camera_distance", "1e3", "m"),
            ("composition.visual_hierarchy", ["A", "A"], None),
            ("composition.visual_hierarchy", ["A", ""], None),
            ("composition.crop_boundary", dict(x=0, y=0, width=10, height=10, extra=1), None),
            ("composition.text_safe_area", dict(x=0, y=0, width=0, height=1), None),
            ("composition.text_safe_area", dict(x=False, y=0, width=10, height=1), None),
            ("unknown.parameter", "合法文本", None)]:
            with self.subTest(path=key, value=value):
                with self.assertRaises(ValueError):
                    pr.validate(key, value, unit)
        pr.validate("camera.shutter_speed", "0.01", "s")
        pr.validate("camera.camera_height", "-12.5", "cm")
        pr.validate("lighting.rim_light_enabled", False, None)
        pr.validate("camera.camera_angle", "俯拍", None)

    def test_VP01_numeric_and_range_boundaries(self):
        for p, row in pr.RULES.items():
            if row["data_type"] not in ("NUMBER", "INTEGER"):
                continue
            _, unit = pr.sample(p)
            with self.subTest(path=p):
                for bad in (True, float("inf"), float("-inf"), float("nan"), "NaN", "3..1"):
                    with self.assertRaises(ValueError):
                        pr.validate(p, bad, unit)
                limits = row["allowed_range"] or {}
                for key, value in limits.items():
                    with self.assertRaises(ValueError):
                        pr.validate(p, value + (1 if key == "maximum" else -1), unit)
                    if key == "exclusive_minimum":
                        with self.assertRaises(ValueError):
                            pr.validate(p, value, unit)
                    else:
                        pr.validate(p, value, unit)


def parameter_probes(path):
    value, unit = pr.sample(path)

    def valid(self):
        pr.validate(path, value, unit)
        self.assertTrue(pr.check_input(record(path), required=True, rim_enabled=True))

    def wrong(self):
        with self.assertRaises(ValueError):
            pr.validate(path, 2 if type(value) is bool else False, unit)

    def empty_array(self):
        with self.assertRaises(ValueError):
            pr.validate(path, [], unit)

    def boundaries(self):
        for invalid in ({}, None, "", "  ", "N/A", "UNSPECIFIED", "PENDING"):
            with self.subTest(value=invalid):
                with self.assertRaises(ValueError):
                    pr.validate(path, invalid, unit)

    def bad_unit(self):
        with self.assertRaisesRegex(ValueError, "UNSUPPORTED_UNIT"):
            pr.validate(path, value, "INVALID_UNIT")

    def applicability_and_unknown(self):
        for patch in (dict(applicable=False), dict(extra="unknown")):
            with self.assertRaises(ValueError):
                pr.check_input(dict(record(path), **patch), required=True)
        incomplete = record(path)
        del incomplete["unit"]
        with self.assertRaisesRegex(ValueError, "STRUCTURE"):
            pr.check_input(incomplete, required=True)

    for probe in (valid, wrong, empty_array, boundaries, bad_unit, applicability_and_unknown):
        name = "test_VP01_" + probe.__name__ + "_" + path.replace(".", "_")
        setattr(DefinitionTests, name, probe)


for parameter in historical("design/parameters.json")["definitions"]:
    parameter_probes(parameter)


class ScopeTests(unittest.TestCase):
    def check_frame(self, *items, references=None):
        pr.validate_scope(list(items), canvas={"width": 1000, "height": 1100},
                          target_kinds={"PERSON": "PERSON", "PRODUCT": "PRODUCT", "HANDLE": "PART",
                                        "FRAME": "FRAME", "PERSON2": "PERSON"},
                          light_roles={"K": "KEY", "F": "FILL", "K2": "KEY", "R": "RIM"},
                          references=references)

    def test_VP02_same_path_multiple_targets(self):
        slot = "composition.subject_position"
        person = entry(slot, "右", target="PERSON")
        self.check_frame(person, entry(slot, "左"), entry(slot, "上方", target="HANDLE"),
                         entry("composition.subject_count", 2, target="PERSON"),
                         entry("composition.subject_count", 1),
                         entry("composition.subject_occupancy", "25", "%", target="PERSON"),
                         entry("composition.product_occupancy", "40", "%"))
        for bad in (dict(person, target="OTHER"), dict(person, target="FRAME"), dict(person, task_id="OTHER"),
                    dict(person, value="下"), entry("composition.product_occupancy", "25", "%", "PERSON"),
                    entry("composition.visual_hierarchy", ["OTHER"], target="FRAME")):
            with self.assertRaises(ValueError):
                self.check_frame(person, bad)

    def test_VP02_safe_crop_aspect_and_object(self):
        safe = entry("composition.text_safe_area", dict(x=100, y=90, width=800, height=750), target="FRAME")
        crop = entry("composition.crop_boundary", dict(x=100, y=50, width=800, height=1000), target="FRAME")
        ratio = entry("composition.aspect_ratio", "4:5", target="FRAME")
        self.check_frame(crop, ratio, safe)
        for invalid in ((crop, safe), (crop, dict(ratio, value="1:1"), safe),
                        (crop, ratio, dict(safe, target="PERSON")),
                        (crop, ratio, dict(safe, value=dict(safe["value"], x=99))),
                        (crop, ratio, dict(safe, value=dict(safe["value"], width=801))),
                        (dict(crop, value=dict(crop["value"], x=210)), ratio, safe)):
            with self.assertRaises(ValueError):
                self.check_frame(*invalid)

    def test_VP03_rim_switch(self):
        switch = entry("lighting.rim_light_enabled", True, light="R")
        direction = entry("lighting.rim_light_direction", "右后", light="R")
        self.check_frame(switch, direction)
        self.check_frame(dict(switch, value=False))
        for args in ((direction,), (dict(switch, value=False), direction),
                     (switch, dict(direction, target="HANDLE")), (switch, dict(direction, light_id="K"))):
            with self.assertRaises(ValueError):
                self.check_frame(*args)

    def test_VP03_per_light_and_shadow(self):
        soft = entry("lighting.light_quality", "SOFT", light="K")
        hard = dict(soft, value="HARD")
        direction = entry("lighting.shadow_direction", "左", light="K")
        self.check_frame(soft, dict(hard, light_id="K2"), direction, dict(direction, light_id="F", value="右"))
        for args in ((soft, hard), (dict(soft, value="纯硬和纯软"),), (dict(soft, value="侧面柔光"),),
                     (direction, dict(direction, value="右")), (dict(soft, light_id="UNDECLARED"),)):
            with self.assertRaises(ValueError):
                self.check_frame(*args)

    def test_VP03_intensity_reference_and_meter(self):
        key = "lighting.key_light_intensity"
        k = entry(key, "70", "%", light="K", basis="BASE")
        f = entry("lighting.fill_light_intensity", 300, "lx", light="F", basis="METER")
        refs = {"BASE": ["PRODUCT", "K", key, "%"], "METER": ["PRODUCT", "F", f["path"], "lx"]}
        self.check_frame(k, f, references=refs)
        self.check_frame(dict(k, value="柔和", basis_ref=None, unit=None))
        for bad in (dict(k, value="80", unit=None), dict(k, value=60, unit=None),
                    dict(f, value="柔和"), dict(k, basis_ref=None), dict(k, light_id="F"),
                    dict(f, basis_ref="BASE"), dict(f, target="PERSON"), dict(k, basis_ref="NO")):
            with self.assertRaises(ValueError):
                self.check_frame(bad, references=refs)


class ConditionalEffects(unittest.TestCase):
    def test_VT01_distance_and_unit_diagnostics(self):
        p = "camera.camera_distance"
        pairs = [("1.0", "m"), ("1.0", "cm"), ("100", "cm"), ("1000", "mm")]
        self.assertEqual(len({pr.canonical(p, *x) for x in pairs}), 4)
        for other in ("cm", "mm"):
            with self.assertRaisesRegex(ValueError, "UNSUPPORTED_CONVERSION"):
                pr.convert(p, "1.0", "m", other)
        with self.assertRaisesRegex(ValueError, "UNSUPPORTED_UNIT"):
            pr.canonical(p, "1.0", "ft")

    def test_VT01_original_equivalence_expectations(self):
        pairs = historical("examples/expected_effects.json")["equivalence_pairs"]
        pr.check_equivalence_pairs(pairs)
        for pair in range(len(pairs)):
            bad = deepcopy(pairs)
            bad[pair]["expected"] = "DIFFERENT" if bad[pair]["expected"] == "SAME" else "SAME"
            with self.assertRaisesRegex(ValueError, "EQUIVALENCE_MISMATCH"):
                pr.check_equivalence_pairs(bad)

    def test_VT01_metadata_only(self):
        base = document(entry("camera.iso", 800))
        for field in ("task_id", "record_id", "audit_note", "memo", "unused_defaults"):
            altered = deepcopy(base)
            altered[field] = {"camera.iso": 100} if field == "unused_defaults" else "new"
            self.assertFalse(pr.visually_changed(base, altered))
        with self.assertRaises(ValueError):
            pr.visually_changed(base, dict(base, unknown="new"))

    def test_VT01_order_precision_repetition_target(self):
        a = entry("camera.focal_length", "35", "mm")
        b = entry("camera.exposure_compensation", "+1", "EV")
        for changed in ([b, a], [a, b, a], [dict(a, value="35.0"), b], [dict(a, target="PERSON"), b]):
            self.assertTrue(pr.visually_changed(document(a, b), document(*changed)))


def one_change(key, start, end, unit=None, light=None, reference=None, end_unit=None):
    def run(self):
        target = "PERSON" if key == "external.action" else "PRODUCT"
        base = document(entry("composition.foreground", "柔焦"),
                        entry(key, start, unit, target, light, reference),
                        entry("color.accent_color", "蓝色"))
        next_doc = deepcopy(base)
        next_doc["instructions"][1].update(value=end, unit=end_unit or unit)
        self.assertEqual(sum(x != y for x, y in zip(base["instructions"], next_doc["instructions"])), 1)
        self.assertFalse(pr.visually_changed(base, deepcopy(base)))
        self.assertTrue(pr.visually_changed(base, next_doc))

    setattr(ConditionalEffects, "test_VT01_single_" + key.replace(".", "_"), run)


for args in [
    ("camera.lens_type", "定焦", "变焦"), ("camera.focal_length", "35", "85", "mm"),
    ("camera.iso", 100, 800), ("camera.exposure_compensation", "-1", "+1", "EV"),
    ("camera.shutter_speed", "1/125", "1/500", "s"), ("camera.aperture", "f/1.8", "f/8"),
    ("camera.depth_of_field", "浅景深", "深景深"),
    ("camera.camera_distance", "1.0", "1.0", "m", None, None, "cm"),
    ("camera.camera_angle", "20", "45", "deg"),
    ("lighting.key_light_direction", "左前", "右后", None, "K"),
    ("lighting.key_light_intensity", "40", "80", "%", "K", "BASE"),
    ("lighting.fill_light_intensity", "30", "50", "%", "F", "FILL_BASE"),
    ("lighting.color_temperature", "5000", "5100", "K", "K"),
    ("color.color_temperature", "5000", "5200", "K"),
    ("composition.subject_position", "左", "右"), ("composition.subject_count", 1, 2),
    ("composition.shot_scale", "近景", "远景"), ("composition.background", "室内", "室外"),
    ("color.background_color", "浅蓝", "米白"),
    ("material_presentation.surface_reflection", "弱反光", "明亮反光"),
    ("external.action", "站立", "行走")]:
    one_change(*args)


if __name__ == "__main__":
    unittest.main()

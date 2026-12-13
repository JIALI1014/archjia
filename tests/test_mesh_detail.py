"""Small OBJ fixtures written only to the temporary test directory."""
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core import mesh_detail as mesh


VERTICES = """o 梁 A
v 0 0 0
v 1 0 0
v 0 2 0
v 0 0 3
"""
FACES = """f 1 3 2
f 1 2 4
f 2 3 4
f 3 1 4
"""
TETRA = VERTICES + FACES


class MeshDetailTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.path = self.base / "模型.obj"
        self.data = {"schema_version": mesh.SCHEMA, "revision": "R02", "mode": "solid",
                     "source": {"path": self.path.name, "unit": "m", "sha256": "a"*64},
                     "tolerance_mm": 0.1, "require_names": True, "expected_extent_mm": [1000, 2000, 3000]}

    def run_obj(self, obj, **options):
        raw = obj.encode("utf-8") if isinstance(obj, str) else obj
        self.path.write_bytes(raw)
        self.data["source"]["sha256"] = hashlib.sha256(raw).hexdigest()
        result = mesh.review(dict(self.data, **options), self.base)
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertFalse(result["native_writes"])
        json.dumps(result, allow_nan=False)
        return result

    def test_named_solid_material_groups_negative_indices_and_exact_seams(self):
        obj = ("\ufeff" + VERTICES + "v 0 0 0\nv 99 99 99\nvt 0 0\nvn 0 0 -1\n"
               "g bottom\nf 5/1/1 3/1/1 -5//1 # lower\ng side\n" + FACES[8:])
        result = self.run_obj(obj)
        self.assertTrue(result["ok"], result)
        m = result["metrics"]
        self.assertEqual((m["faces"], m["objects"], m["closed_oriented_shells"]), (4, 1, 1))
        self.assertEqual(m["extent_mm"], [1000, 2000, 3000])
        self.assertEqual(m["unused_positions"], 1)

    def test_open_quad_and_group_name_without_object(self):
        obj = "g Pane\nv 0 0 0\nv 2 0 0\nv 2 1 0\nv 0 1 0\nf 1 2 3 4\n"
        self.data["expected_extent_mm"] = [2000, 1000, 0]
        self.assertFalse(self.run_obj(obj)["ok"])
        result = self.run_obj(obj, mode="surface")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["metrics"]["boundary_edges"], 4)
        self.assertEqual(result["samples"]["boundary_edges"][0]["object"], "Pane")

    def test_single_face_reversed_vs_inside_out_shell(self):
        partial = self.run_obj(TETRA.replace("1 3 2", "1 2 3"))
        self.assertFalse(partial["ok"])
        self.assertEqual(partial["metrics"]["winding_conflicts"], 3)
        self.assertEqual(partial["metrics"]["inward_shells"], 0)
        all_back = self.run_obj(VERTICES + "f 1 2 3\nf 1 4 2\nf 2 4 3\nf 3 4 1\n")
        self.assertFalse(all_back["ok"])
        self.assertEqual(all_back["metrics"]["winding_conflicts"], 0)
        self.assertEqual(all_back["metrics"]["inward_shells"], 1)

    def test_duplicates_across_winding_start_vertex_and_split_indices(self):
        result = self.run_obj(TETRA + "v 0 0 0\nf 3 5 2\n")
        self.assertFalse(result["ok"])
        m = result["metrics"]
        self.assertEqual(m["duplicate_faces"], 1)
        self.assertEqual(m["non_manifold_edges"], 3)
        self.assertEqual(result["samples"]["duplicate_faces"][0]["related_line"], 6)

    def test_short_edge_collinear_and_repeated_vertex(self):
        obj = TETRA + "v 0.5 0 0\nv 0 0.00005 0\nf 1 5 2\nf 1 2 6\nf 1 3 1 4\n"
        result = self.run_obj(obj)
        self.assertFalse(result["ok"])
        self.assertEqual(result["metrics"]["degenerate_faces"], 3)
        self.assertEqual(result["metrics"]["closed_oriented_shells"], 1)

    def test_vertex_only_touch_counts_even_without_bad_edges(self):
        obj = TETRA + "v -1 0 0\nv 0 -2 0\nv 0 0 -3\nf 1 5 6\nf 1 7 5\nf 5 7 6\nf 6 7 1\n"
        result = self.run_obj(obj, expected_extent_mm=[2000, 4000, 6000])
        self.assertFalse(result["ok"])
        self.assertEqual(result["metrics"]["non_manifold_vertices"], 1)
        self.assertEqual(result["metrics"]["non_manifold_edges"], 0)
        self.assertEqual(result["metrics"]["closed_oriented_shells"], 2)

    def test_names_optional_and_object_boundaries_isolate_topology(self):
        obj = TETRA.replace("o 梁 A\n", "") + "o A\n" + FACES + "o a\n" + FACES
        self.assertFalse(self.run_obj(obj)["ok"])
        result = self.run_obj(obj, require_names=False)
        self.assertTrue(result["ok"], result)
        m = result["metrics"]
        self.assertEqual((m["unnamed_objects"], m["duplicate_names"], m["duplicate_faces"]), (1, 1, 0))
        self.assertEqual(m["closed_oriented_shells"], 3)

    def test_all_units_and_tolerance_boundary(self):
        for unit, scale in (("mm", 1), ("cm", 10), ("m", 1000), ("in", 25.4), ("ft", 304.8)):
            self.data["source"]["unit"] = unit
            target = [scale+0.1, 2*scale, 3*scale]
            result = self.run_obj(TETRA, expected_extent_mm=target)
            self.assertTrue(result["ok"], result)
            target[0] += 0.001
            self.assertFalse(self.run_obj(TETRA, expected_extent_mm=target)["ok"])
        del self.data["expected_extent_mm"]
        result = self.run_obj(TETRA)
        self.assertTrue(result["ok"])
        self.assertTrue(result["warnings"])

    def test_no_invalid_mesh_silently_passes(self):
        for obj in (b"", b"\xff", VERTICES, TETRA + "f 0 2 3", TETRA + "f 5 2 3",
                    TETRA + "f -5 -1 -2", TETRA + "f 1 2", TETRA + "v NaN 0 0",
                    TETRA + "v 1e999 2 3", TETRA + "curv 1 2 3", TETRA + "f 1// 2 3"):
            with self.subTest(obj=obj):
                result = self.run_obj(obj)
                self.assertFalse(result["ok"])
                self.assertTrue(result["blocks"])
        with patch.object(mesh, "MAX_CORNERS", 11):
            self.assertFalse(self.run_obj(TETRA)["ok"])

    def test_missing_changed_and_stale_during_check(self):
        self.assertFalse(mesh.review(self.data, self.base)["ok"])
        self.path.write_text(TETRA, encoding="utf-8")
        result = mesh.review(self.data, self.base)
        self.assertFalse(result["ok"])
        self.assertFalse(result["metrics"])
        analyse = mesh._analyse

        def mutate(*args):
            analyse(*args)
            self.path.write_bytes(b"# new")

        self.data["source"]["sha256"] = hashlib.sha256(self.path.read_bytes()).hexdigest()
        with patch.object(mesh, "_analyse", side_effect=mutate):
            self.assertFalse(mesh.review(self.data, self.base)["ok"])

    def test_reject_invalid_manifest_and_nonlocal_inputs(self):
        for options in ({"mode": "auto"}, {"require_names": 1}, {"expected_extent_mm": [1, 2]},
                        {"expected_extent_mm": [1, -1, 0]}, {"tolerance_mm": True}, {"tolerance_mm": -0.1},
                        {"tolerance_mm": float("nan")}, {"revision": ""}, {"extra": True}):
            with self.assertRaises(ValueError):
                mesh.review(dict(self.data, **options), self.base)
        for key, values in (("path", ["../model.obj", "//server/x.obj", "https://remote/a.obj",
                                     "C:/x.obj", "x.obj:foo.obj", "NUL.obj", "/x.obj", "model.dwg"]),
                            ("unit", ["auto", None]), ("sha256", ["bad", None])):
            for value in values:
                with self.assertRaises(ValueError):
                    mesh.review(dict(self.data, source={**self.data["source"], key: value}), self.base)

    def test_reject_redirect(self):
        try:
            self.path.symlink_to(self.base / "missing.obj")
        except OSError:
            # Windows often disallows unprivileged symlink creation. Exercise
            # the separate Windows reparse-point branch without elevated rights.
            self.path.write_bytes(b"file")
            original = Path.lstat

            def reparse(path):
                info = original(path)
                if path == self.path:
                    return SimpleNamespace(st_mode=info.st_mode, st_file_attributes=0x400)
                return info

            with patch.object(Path, "lstat", reparse), self.assertRaises(ValueError):
                mesh.review(self.data, self.base)
            return
        with self.assertRaises(ValueError):
            mesh.review(self.data, self.base)


if __name__ == "__main__":
    unittest.main()

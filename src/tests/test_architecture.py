"""アーキテクチャ図の定義（data/architecture.json）が実装と IaC から乖離していないことを確かめる。"""
import json
import os
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path(os.getenv("DATA_DIR", HERE.parent.parent / "data"))
SPEC = json.loads((DATA / "architecture.json").read_text(encoding="utf-8"))
COMPONENTS = {c["id"]: c for c in SPEC["components"]}
# リポジトリでは src/tests → src/app、コンテナーでは /srv/tests → /srv/app
APP = HERE.parent / "app" / "main.py"
REPO = HERE.parent.parent
SOURCES = {"src/app/main.py": APP, "scripts/setup_knowledge.py": REPO / "scripts" / "setup_knowledge.py"}
BICEP = REPO / "infra" / "resources.bicep"
LIVE_KEYS = {"entra:search", "entra:cognitive", "search:meta", "search:docs", "search:retrieve", "openai:chat", "foundry:decision"}


class ArchitectureSpecTests(unittest.TestCase):
    def test_steps_reference_defined_components(self):
        for flow in SPEC["flows"]:
            for i, step in enumerate(flow["steps"]):
                with self.subTest(flow=flow["id"], step=i + 1):
                    self.assertIn(step["from"], COMPONENTS)
                    self.assertIn(step["to"], COMPONENTS)
                    for key in ("input", "message", "process", "output", "packet"):
                        self.assertTrue(step.get(key), key)
                    if "match" in step:
                        self.assertIn(step["match"], LIVE_KEYS)
        for a, b in SPEC["links"]:
            self.assertIn(a, COMPONENTS)
            self.assertIn(b, COMPONENTS)

    def test_components_fit_inside_their_zone(self):
        zones = SPEC["zones"]
        for c in SPEC["components"]:
            w, h = c.get("w", 170), 50
            inside = [z for z in zones if z["x"] <= c["x"] - w / 2 and c["x"] + w / 2 <= z["x"] + z["w"]
                      and z["y"] <= c["y"] - h / 2 and c["y"] + h / 2 <= z["y"] + z["h"]]
            self.assertEqual(len(inside), 1, c["id"])

    def test_api_steps_exist_as_routes(self):
        routes = set(re.findall(r'@app\.(get|post)\("([^"]+)"\)', APP.read_text(encoding="utf-8")))
        routes = {f"{m.upper()} {p}" for m, p in routes}
        for flow in SPEC["flows"]:
            for step in flow["steps"]:
                if "api" in step:
                    self.assertIn(step["api"], routes)
            if flow.get("live"):
                self.assertIn(f"POST {flow['live']}", routes)

    def test_code_references_exist_in_source(self):
        checked = 0
        for flow in SPEC["flows"]:
            for step in flow["steps"]:
                ref = step.get("code")
                if not ref or not SOURCES[ref["file"]].exists():
                    continue
                self.assertIn(ref["contains"], SOURCES[ref["file"]].read_text(encoding="utf-8"), ref)
                checked += 1
        self.assertGreater(checked, 0)

    def test_azure_components_are_declared_in_bicep(self):
        if not BICEP.exists():
            self.skipTest("infra/ はコンテナー イメージに含まれない")
        declared = set(re.findall(r"^resource \w+ '([^@']+)@", BICEP.read_text(encoding="utf-8"), re.M))
        drawn = {c["armType"] for c in SPEC["components"] if c.get("armType")}
        drawn |= {t for z in SPEC["zones"] for t in z.get("armTypes", [])}
        self.assertLessEqual(drawn, declared)
        # 図に描かれていない Bicep リソースがないこと（子リソースと RBAC は親コンポーネントの説明に含める）
        missing = [t for t in declared - drawn if t != "Microsoft.Authorization/roleAssignments"
                   and not any(t.startswith(d + "/") for d in drawn)]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()

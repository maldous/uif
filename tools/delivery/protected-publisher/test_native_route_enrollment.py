"""Native publisher routes are explicit configuration, never code defaults."""
import json
from copy import deepcopy
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch


HERE=Path(__file__).resolve().parent


class NativeRouteEnrollment(unittest.TestCase):
    def setUp(self):
        self.module=runpy.run_path(str(HERE/"finish-document"))
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config=self.root/"native-routes.json"
        self.data=json.loads((HERE/"native-routes.json").read_text())
        self.g=self.module["native_routes"].__globals__
        self.enterContext(patch.dict(self.g,_NATIVE_ROUTE_CONFIG=self.config,svc=self.root/"service"))

    def write(self,data):
        self.config.write_text(json.dumps(data));self.config.chmod(0o600)

    def test_unknown_key_has_no_default_storage_or_identity(self):
        self.write(self.data)
        with self.assertRaises(SystemExit):
            self.module["native_route"]("not-enrolled")
        with self.assertRaises(SystemExit):
            self.module["native_stage_path"]({"route_key":"not-enrolled"})

    def test_configured_unfamiliar_project_is_selected_by_its_own_identity(self):
        data=deepcopy(self.data)
        route=data["routes"].pop("uif")
        route.update(team_id="11111111-2222-4333-8444-555555555555",team_key="FRESH",
                     project_id="66666666-7777-4888-8999-aaaaaaaaaaaa",project_slug="fresh-project",
                     repository="example/fresh-product",identifier_prefix="FRESH",legacy_unbound=True)
        data["routes"]={"fresh-native":route}
        self.write(data)
        item={"Identifier":"FRESH-17","TeamID":route["team_id"],"TeamKey":"FRESH",
              "ProjectID":route["project_id"],"ProjectSlug":"fresh-project"}
        selected=self.module["native_route_for_item"](item)
        self.assertEqual(selected["key"],"fresh-native")
        self.assertEqual(self.module["native_stage_path"]({"route_key":"fresh-native"}),
                         self.root/"service/home/.local/share/uif/local-inference/outgoing.git")

    def test_ambiguous_legacy_match_and_bad_storage_are_held(self):
        data=deepcopy(self.data)
        duplicate=deepcopy(data["routes"]["uif"])
        duplicate["storage_subpath"]="project-routes/duplicate"
        data["routes"]["duplicate"]=duplicate
        self.write(data)
        with self.assertRaises(SystemExit):
            self.module["native_routes"]()

    def test_publisher_and_reentry_take_the_destination_from_enrollment(self):
        publish=runpy.run_path(str(HERE/"publish-document"))
        reentry=runpy.run_path(str(HERE/"original_reentry.py"))
        route=json.loads((HERE/"native-routes.json").read_text())["routes"]["uif"]
        self.assertEqual(publish["REPO"],route["repository"])
        self.assertEqual(reentry["REPO"],route["repository"])
        self.assertEqual(reentry["PROJECT"],route["project_slug"])
        self.assertNotIn('REPO = "maldous/uif"',(HERE/"publish-document").read_text())
        self.assertNotIn('PROJECT = "21558318e036"',(HERE/"original_reentry.py").read_text())
        data=deepcopy(self.data)
        data["routes"]["uif"]["storage_subpath"]="../escape"
        self.write(data)
        with self.assertRaises(SystemExit):
            self.module["native_routes"]()


if __name__=="__main__":
    unittest.main()

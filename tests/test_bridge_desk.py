import json
import unittest

from kevoroom.bridge_desk import (
    BridgeDeskError, CHECKLIST_ITEMS, contract_preview, export_checklist,
    gated_write_checklist, parse_schema)

DDL = """
CREATE TABLE tbl_cust (cust_no INTEGER PRIMARY KEY, cust_nm TEXT NOT NULL,
    pwd_hash TEXT, region_cd TEXT);
CREATE TABLE tbl_ord (ord_no INTEGER PRIMARY KEY, cust_ref INTEGER,
    tot_amt REAL, FOREIGN KEY (cust_ref) REFERENCES tbl_cust(cust_no));
CREATE VIEW v_open AS SELECT ord_no FROM tbl_ord;
"""


class BridgeDeskTests(unittest.TestCase):
    def test_parse_ddl_and_preview(self):
        schema = parse_schema(DDL)
        self.assertEqual(set(schema), {"tbl_cust", "tbl_ord", "v_open"})
        preview = contract_preview(DDL)
        self.assertEqual(preview["default_mode"], "read-only")
        self.assertTrue(preview["preview_only"])
        self.assertEqual(preview["sensitive_columns"], ["tbl_cust.pwd_hash"])
        self.assertFalse(preview["tables"]["tbl_cust"]["properties"]
                         ["pwd_hash"]["readable"])
        self.assertEqual(preview["tables"]["v_open"]["operations"],
                         ["list", "get"])
        self.assertEqual(preview["relations"][0]["confidence"], 1.0)
        self.assertIn("declared FOREIGN KEY",
                      preview["relations"][0]["evidence"])

    def test_parse_evidence_json(self):
        evidence = json.dumps({"tables": [{
            "name": "tbl_item", "kind": "table",
            "columns": [{"name": "item_no", "declared_type": "INTEGER",
                         "not_null": True, "pk_position": 1},
                        {"name": "api_token", "declared_type": "TEXT"}],
            "declared_fks": []}], "views": []})
        preview = contract_preview(evidence)
        self.assertEqual(preview["tables"]["tbl_item"]["primary_key"],
                         ["item_no"])
        self.assertEqual(preview["sensitive_columns"], ["tbl_item.api_token"])

    def test_bad_paste_refused(self):
        for bad in ("", "hello", "{not json", '{"tables": []}'):
            with self.assertRaises(BridgeDeskError, msg=bad):
                contract_preview(bad)

    def test_checklist_and_export_honesty(self):
        preview = contract_preview(DDL)
        state = gated_write_checklist(preview, "tbl_cust", "insert")
        self.assertFalse(state["ready"])
        self.assertEqual(len(state["missing"]), len(CHECKLIST_ITEMS))
        out = export_checklist(preview, "tbl_cust", "insert")
        self.assertIn("[NOT READY]", out["markdown"])
        self.assertIn("Missing before any write:", out["markdown"])
        self.assertFalse(out["ready"])
        all_ids = [item_id for item_id, _ in CHECKLIST_ITEMS]
        out = export_checklist(preview, "tbl_cust", "insert", all_ids)
        self.assertTrue(out["ready"])
        self.assertIn("[READY]", out["markdown"])
        self.assertEqual(out["json"]["stamp"], "READY")
        self.assertTrue(out["filename"].endswith(".md"))

    def test_view_and_unknown_write_refused(self):
        preview = contract_preview(DDL)
        with self.assertRaises(BridgeDeskError):
            gated_write_checklist(preview, "v_open", "insert")
        with self.assertRaises(BridgeDeskError):
            gated_write_checklist(preview, "nope", "insert")
        with self.assertRaises(BridgeDeskError):
            gated_write_checklist(preview, "tbl_cust", "drop")


if __name__ == "__main__":
    unittest.main()

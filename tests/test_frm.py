"""Small synthetic forms. No proprietary designer or network required."""

import json
import unittest
from pathlib import Path
from xml.etree.ElementTree import ParseError

from app.extract import parse
from app.model import Extract

FORM = (Path(__file__).parents[1] / "examples/finereport.frm").read_text()


def inspect(xml=FORM, assets=None):
    return parse(
        Extract(format="FineReport", name="支付分析", content=xml), assets or {}
    )


class FormTests(unittest.TestCase):
    def test_tab_scopes_and_grains(self):
        result = inspect()
        form = result["form"]
        self.assertEqual(form["status"], "OK")
        sales, overview, trend = form["components"]
        self.assertEqual(sales["title"], trend["title"])
        self.assertEqual(sales["tabs"][0]["title"], "渠道明细")
        self.assertFalse(trend["tabs"][0]["selected"])
        self.assertEqual(trend["tabs"][0]["title"], "均值分析")
        self.assertEqual(len(form["fields"]), 2)
        self.assertEqual([x["function"] for x in form["metric_terms"]], ["SUM", "AVG"])
        self.assertEqual(
            [x["aliases"] for x in form["metric_terms"]],
            [["支付总金额"], ["平均支付金额"]],
        )
        self.assertEqual(form["fields"][1]["usages"], ["SUMMARY", "LIST"])
        self.assertEqual(
            [x["formula"] for x in result["candidates"]],
            ["SUM(pay_amount)", "AVG(pay_amount)"],
        )
        self.assertEqual(form["bindings"][-1]["source_block"], sales["path"])
        self.assertEqual(form["bindings"][-1]["cell"], "B2")
        self.assertEqual(form["bindings"][1]["header"], "B1")
        self.assertEqual(form["bindings"][-1]["component"], overview["path"])
        self.assertFalse(form["datasets"][1]["observed"])
        self.assertEqual(len(form["parameters"][0]["sources"]), 3)
        self.assertTrue(form["parameters"][0]["range"])

    def test_nested_and_missing_titles(self):
        inner = FORM[FORM.index("<Layout ") : FORM.index("</Layout>") + 9]
        xml = FORM.replace(
            inner,
            "<WCardMainBorderLayout><WCardLayout><Widget>"
            + inner
            + "</Widget></WCardLayout></WCardMainBorderLayout>",
        ).replace("<Form>", '<Form xmlns="urn:demo">')
        f = inspect(xml)["form"]
        self.assertEqual(len(f["components"]), 3)
        tabs = f["components"][-1]["tabs"]
        self.assertIsNone(tabs[0]["title"])
        self.assertEqual(tabs[1]["index"], 1)
        self.assertIn("TAB_COUNT_MISMATCH", [w["code"] for w in f["warnings"]])

    def test_detail_and_ordinal(self):
        xml = """<FormBook><Container><WTitleLayout><body><FormElementCase>
          <C c="26" r="2"><O t="DSColumn"><Attributes dsName="a" column="0"/><RG class="b.FunctionGrouper"><Attr divideMode="1"/></RG></O></C>
          </FormElementCase></body></WTitleLayout>
          <ComboBox name="Title_filter"/><Widget class="demo.VendorWidget"/></Container></FormBook>"""
        result = inspect(xml)
        f = result["form"]
        self.assertFalse(result["candidates"])
        self.assertEqual(len(f["components"]), 1)
        self.assertFalse(f["components"][0]["title"])
        self.assertEqual(f["parameters"], [])
        self.assertEqual(f["bindings"][0]["cell"], "AA3")
        self.assertEqual(f["fields"][0]["ordinal"], "0")
        self.assertEqual(f["fields"][0]["usages"], ["LIST"])
        self.assertIn("UNKNOWN_WIDGET", [w["code"] for w in f["warnings"]])

    def test_unresolved_is_not_guessed(self):
        for target in ["=Sheet2!B2", "=B2+C2", "=Z1"]:
            f = inspect(FORM.replace("=B2", target))["form"]
            self.assertIn("CHART_REF_UNRESOLVED", [w["code"] for w in f["warnings"]])
            self.assertFalse(
                any(x["origin"] == "CHART_RESOLVED" for x in f["bindings"])
            )
        f = inspect(FORM.replace("=B2", "=B2:C2"))["form"]
        self.assertEqual(
            [b["cell"] for b in f["bindings"] if b["origin"] == "CHART_RESOLVED"],
            ["B2", "C2"],
        )
        xml = FORM.replace('blockId="sales"', 'blockId="elsewhere"')
        self.assertEqual(inspect(xml)["form"]["status"], "PARTIAL")

    def test_reject_unsafe_mappings_and_mask_values(self):
        for sql in [
            "SELECT SUM(x) AS amount FROM t",
            "SELECT * FROM t LIMIT 1",
            "SELECT * FROM t WHERE k='s3nsitive'",
            "SELECT * FROM t JOIN x ON t.x=x.id",
            "SELECT * FROM t; SELECT * FROM t",
            "SELECT * FROM ${tbl}",
        ]:
            xml = FORM.replace(
                "SELECT channel, pay_amount AS amount FROM dwd.payment", sql
            ).replace('type="date"', 'type="date" defaultValue="s3nsitive"')
            result = inspect(xml)
            self.assertNotIn("s3nsitive", json.dumps(result))
            self.assertEqual(result["skipped"], 2)
            self.assertFalse(result["candidates"])
        wrong = {
            "dwd.payment": {
                "kind": "table",
                "columns": [],
                "domain": "demo",
                "level": 1,
            }
        }
        self.assertFalse(inspect(assets=wrong)["candidates"])

    def test_unknown_functions_and_dtd(self):
        f = inspect(
            FORM.replace("demo.SumFunction", "plugin.NewFunction").replace(
                "AverageFunction", "NoneFunction"
            )
        )["form"]
        self.assertEqual(f["bindings"][1]["usage"], "SUMMARY")
        self.assertEqual(f["bindings"][1]["function"], "UNKNOWN")
        self.assertEqual(f["bindings"][4]["usage"], "LIST")
        self.assertEqual(len(f["metric_terms"]), 1)
        for xml in [
            "<Form>",
            "<!DOCTYPE Form><Form/>",
            "<Form>" + "<a>" * 82 + "</a>" * 82 + "</Form>",
        ]:
            with self.assertRaises((ParseError, ValueError)):
                inspect(xml)

    def test_scoped_titles_parameters_and_header_scan(self):
        xml = FORM.replace('r="1"><O t="DSColumn"', 'r="3"><O t="DSColumn"').replace(
            "=B2", "=B4"
        )
        xml = xml.replace(
            '<Label text="支付概览"/>',
            '<TitleBoundsWidget><Widget class="demo.Label" text="支付概览"/></TitleBoundsWidget>',
        )
        xml = xml.replace(
            "</ParaContainer>",
            '<ComboBox name="Title_filter" paramName="header"/><ComboBox name="month" type="number" multi="true"/></ParaContainer>',
        )
        form = inspect(xml)["form"]
        self.assertEqual(form["bindings"][1]["header"], "B1")
        self.assertEqual(form["fields"][0]["lineage"]["column"], "channel")
        self.assertEqual(form["fields"][1]["functions"], ["SUM", "AVG"])
        self.assertEqual(form["components"][-1]["title"], "支付概览")
        self.assertEqual(len(form["parameters"]), 1)
        self.assertTrue(form["parameters"][0]["multi"])
        self.assertIn("PARAMETER_TYPE_CONFLICT", [w["code"] for w in form["warnings"]])

    def test_nested_card_titles_never_leak_to_parent(self):
        inner = FORM[FORM.index("<Layout ") : FORM.index("</Layout>") + 9]
        xml = FORM.replace(
            inner,
            "<WCardMainBorderLayout><WCardLayout><Widget>"
            + inner
            + "</Widget><Widget/></WCardLayout></WCardMainBorderLayout>",
        )
        f = inspect(xml)["form"]
        self.assertIsNone(f["components"][0]["tabs"][0]["title"])
        self.assertEqual(f["components"][0]["tabs"][1]["title"], "渠道明细")

    def test_upstream_aggregate_keeps_lineage_without_double_counting(self):
        xml = FORM.replace(
            "SELECT channel, pay_amount AS amount FROM dwd.payment",
            "SELECT p.channel, SUM(p.pay_amount) AS amount FROM dwd.payment p WHERE p.pay_status='secret-string' GROUP BY p.channel",
        )
        result = inspect(xml)
        lineage = result["form"]["fields"][1]["lineage"]
        self.assertEqual(lineage["aggregate"], "SUM")
        self.assertEqual(lineage["column"], "pay_amount")
        self.assertEqual(lineage["clauses"], ["group", "where"])
        self.assertTrue(lineage["review"])
        self.assertNotIn("secret-string", json.dumps(result))
        self.assertEqual(result["candidates"], [])

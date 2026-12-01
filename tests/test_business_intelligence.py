import json
import unittest

import commandagi
from commandagi import (
    CommandAGI,
    analyze_revenue_funnel,
    command_from_session_opportunity,
    compute_market_share,
    compute_unit_economics,
    create_business_command,
    evaluate_experiment,
    filter_datasets,
    rollup_telemetry_to_business,
)


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload
        self.status_code = 200

    def json(self):
        return {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {"content": [{"type": "text", "text": json.dumps(self._payload)}]},
        }


class _FakeHttp:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def post(self, url, headers=None, data=None, timeout=None):
        body = json.loads(data)
        self.calls.append(body["params"])
        return _FakeResponse(self.reply)


class TestBusinessIntelligenceSDK(unittest.TestCase):
    def test_unit_economics_and_market_share(self):
        econ = compute_unit_economics(
            {
                "mrrUsd": 100_000,
                "activeCustomers": 500,
                "newCustomers": 50,
                "salesMarketingSpendUsd": 25_000,
                "grossMarginPct": 80,
                "monthlyChurnRate": 0.02,
                "startingMrrUsd": 90_000,
                "expansionMrrUsd": 15_000,
                "churnedMrrUsd": 5_000,
            }
        )
        self.assertEqual(econ["arrUsd"], 1_200_000.0)
        self.assertEqual(econ["cacUsd"], 500.0)
        self.assertEqual(econ["ltvUsd"], 8000.0)
        self.assertEqual(econ["ltvToCac"], 16.0)
        self.assertEqual(econ["netDollarRetentionPct"], 111.11)

        market = compute_market_share(
            {"name": "Cloud CAD", "lens": "sensor_tower", "region": "US"},
            [{"name": "Incumbent", "estimatedMonthlyRevenueUsd": 400_000}],
            {"name": "Venture", "mrrUsd": 100_000},
        )
        self.assertEqual(market["selfRank"], 2)
        self.assertEqual(market["selfSharePct"], 20.0)

    def test_funnel_experiment_and_guardrails(self):
        funnel = analyze_revenue_funnel(
            [
                {"id": "visit", "name": "Visit", "visitors": 4000},
                {"id": "checkout", "name": "Checkout", "visitors": 400, "benchmarkConversionRate": 0.15},
                {"id": "paid", "name": "Paid", "visitors": 200},
            ],
            avg_order_value_usd=100.0,
        )
        self.assertEqual(funnel["biggestLeakStepId"], "checkout")
        self.assertGreater(funnel["totalRevenueAtRiskUsd"], 0)

        readout = evaluate_experiment(
            {
                "name": "Annual Toggle",
                "monthlyTraffic": 10_000,
                "control": {"visitors": 3000, "conversions": 120, "revenueUsd": 12_000},
                "variant": {"visitors": 3000, "conversions": 180, "revenueUsd": 21_600},
            }
        )
        self.assertEqual(readout["decision"], "ship_variant")
        self.assertGreater(readout["estimatedAnnualImpactUsd"], 300_000)

        with self.assertRaises(ValueError):
            create_business_command(
                {
                    "title": "Unsafe high risk auto",
                    "target": "ads:meta",
                    "riskClass": "high",
                    "approvalPolicy": "auto_within_limit",
                    "rollbackPlan": "Pause",
                }
            )

    def test_client_namespaces_and_telemetry_rollup(self):
        http = _FakeHttp({"ok": True, "threadId": "th_py_1"})
        cagi = CommandAGI(api_key="cagi_test", http=http)

        cmd = cagi.commands.from_session_opportunity(
            {
                "id": "opp-py-1",
                "sessionId": "sess_9",
                "path": "/pricing",
                "estimatedMonthlyLossUsd": 2400,
                "recommendedFix": "Clarify annual discount",
            }
        )
        cagi.commands.submit(cmd)
        self.assertEqual(http.calls[0]["name"], "create_thread")
        self.assertIn("owner_review", http.calls[0]["arguments"]["intent"])

        ds = cagi.datasets.query(
            {"lens": "sensor_tower", "status": "modeled"},
            catalog=[
                {"id": "st-1", "name": "App Store Est", "lens": "sensor_tower", "status": "modeled"},
                {"id": "fp-1", "name": "Stripe", "lens": "first_party", "status": "observed"},
            ],
        )
        self.assertEqual([d["id"] for d in ds], ["st-1"])

        rollup = cagi.telemetry.rollup(
            [
                {"sid": "s1", "type": "pageview", "path": "/pricing"},
                {"sid": "s1", "type": "rage_click", "path": "/pricing"},
            ],
            [{"sid": "s1", "amountUsd": 149}],
        )
        self.assertEqual(rollup["businessRollup"]["revenueObservedUsd"], 149.0)
        self.assertEqual(rollup["telemetrySummary"]["rageClicks"], 1)


if __name__ == "__main__":
    unittest.main()

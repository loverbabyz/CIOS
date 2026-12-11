import json
from pathlib import Path
from tempfile import TemporaryDirectory

from django.test import SimpleTestCase

from cios.mobile_file_evidence import mobile_evidence
from cios_app.diagnostics.files import choose_input


class MobileSDKReports(SimpleTestCase):
    def analyze(self, lines):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.log"
            source.write_text("\r\n".join(lines), encoding="utf-8-sig")
            route = choose_input("synthetic.txt", source.read_bytes())
            return route, mobile_evidence(source)

    def test_android_distinguishes_state_error_and_response_shape(self):
        stamp = "2030-01-01 11:12:13.456 E "
        def row(tag, body):
            return f"{stamp}{tag}: [{tag}] {body}"
        bad = row("Hub5TicketRequiredInterceptor", "checkAsyncResponse fail: java.lang.IllegalStateException: "
                  "Expected BEGIN_OBJECT but was BEGIN_ARRAY at line 1 column 55 path $.data")
        route, mobile = self.analyze(["synthetic header", row("ICSBleManager", "processData errorCode=0"),
                                      bad, row("ICSICCECarKeyImpl", "keySync ble not connected"), bad])
        self.assertEqual((route, mobile["platforms"], mobile["records"]), ("input.log", ["Android"], 4))
        error, state = mobile["findings"]
        self.assertEqual((error["line"], error["lastLine"], error["count"], state["kind"]), (3, 5, 2, "状态"))

    def test_harmony_uses_physical_lines_and_keeps_wallet_and_api_returns_separate(self):
        prefix = "5031: 2030/03/02 10:20:30:4 💛[I]: [ "
        def row(tag, body):
            return prefix + tag + " ] " + body
        def callback(message):
            opts = json.dumps([dict(errorCode=10046, errorMsg=message)], ensure_ascii=False)
            return row("[DK] RpaClient", "onParkStop, errorOptions: " + opts)
        route, mobile = self.analyze(["truncated first line", row("LegacyCarKeyImpl", "enter send result: 110004"),
            row("API-EXIT", 'send result: {"code":110004}'), callback("挡位被干预，请上车接管！"),
            callback("synthetic private text"), row("WALLET-API-EXIT", 'getKey result: {"code":110012}'),
            row("API-EXIT", 'getKey result: {"code":0}'), row("API-EXIT", 'send result: {"code":false}')])
        self.assertEqual((route, mobile["platforms"]), ("input.log", ["HarmonyOS"]))
        rows = mobile["findings"]
        self.assertEqual([r["line"] for r in rows], [2, 3, 4, 5, 6, 7])
        self.assertEqual((rows[0]["time"], rows[4]["area"], rows[5]["kind"]),
                         ("2030/03/02 10:20:30:4", "钱包", "成功返回"))
        self.assertIn("挡位", rows[2]["detail"])
        self.assertNotIn("挡位", rows[3]["detail"])
        self.assertNotIn("private", str(rows))

    def test_format_match_does_not_require_a_failure_or_trust_generic_text(self):
        _, mobile = self.analyze(["2030-01-01 12:00:00.000 D ICSBleManager: [ICSBleManager] synthetic"])
        self.assertEqual(mobile["findings"], [])
        self.assertEqual(self.analyze(['2030/01/01 12:00:00:123 [I]: [ API-EXIT ] send result: {"code":77}',
                                       "embedded [ICSBleManager] errorCode=88"]), (None, None))

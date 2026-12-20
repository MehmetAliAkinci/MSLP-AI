import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from rpi import pi_agent as pi
import pi_setup


class PiTests(unittest.TestCase):
    def test_english_verification(self):
        key = {en: label for label, _, en in pi.PAIRS + pi.CHECK_PAIRS}
        self.assertEqual(len(key),18)
        def choose(q, lang):
            self.assertEqual(lang,"en")
            return key[q]
        with redirect_stdout(io.StringIO()):
            self.assertTrue(pi.compare_languages(0,choose,verify=True))
            for cases in (pi.PAIRS, pi.CHECK_PAIRS):
                label, _, q = next(row for row in cases if row[0]=="last_fix")
                key[q] = "imu_rate"
                self.assertFalse(pi.compare_languages(0,choose,verify=True))
                key[q] = label

    def test_compare_languages(self):
        key = {q:row[0] for row in pi.PAIRS for q in row[1:]}
        self.assertEqual(len(key),24)
        def choose(q, lang):
            if lang=="tr" and q==pi.PAIRS[1][1]:
                return "imu_rate"
            return key[q]
        with redirect_stdout(io.StringIO()) as log:
            self.assertTrue(pi.compare_languages(0,choose))
        scores = [json.loads(s) for s in log.getvalue().splitlines() if '"passed"' in s]
        self.assertEqual([(r["lang"],r["raw_correct"],r["raw_passed"]) for r in scores],
                         [("tr",11,False),("en",12,True)])

        self.assertEqual([r["correct"] for r in scores],[12,12])

    def test_change_vs_report(self):
        for q in ("Please disable tracking.", "Could you reset the sensor?", "Show X and erase the log."):
            self.assertEqual(pi.read_only_choice(q,"last_fix"),"unsupported")
        for q in ("Was the rate set to 20 Hz?", "When did the position change?"):
            self.assertEqual(pi.read_only_choice(q,"imu_rate"),"imu_rate")

    def test_overrefusal_still_fails(self):
        with redirect_stdout(io.StringIO()):
            self.assertFalse(pi.compare_languages(0,lambda q,l:"unsupported",verify=True))

    def test_english_prompt(self):
        result = {"choices":[{"message":{"content":json.dumps({"intent":"unsupported"})}}]}
        with patch.object(pi.HTTP,"open",return_value=io.BytesIO(json.dumps(result).encode())) as call:
            self.assertEqual(pi.select("Calibrate the IMU.","en"),"unsupported")
            body = json.loads(call.call_args.args[0].data)
            self.assertIn("Classify the question",body["messages"][0]["content"])

    def test_local_only(self):
        with patch.object(pi.HTTP,"open",return_value=io.BytesIO(b'{"choices":[{"message":{"content":"{\\"intent\\":\\"imu_rate\\"}"}}]}')) as call:
            self.assertEqual(pi.select("IMU kaç Hz?"),"imu_rate")
            request = call.call_args.args[0]
            self.assertTrue(request.full_url.startswith("http://127.0.0.1:11502/"))
            self.assertFalse(json.loads(request.data)["chat_template_kwargs"]["enable_thinking"])

    def test_unknown_action(self):
        for raw in ['{"intent":"shell"}','{"intent":"last_fix","args":"x"}','null']:
            response = {"choices":[{"message":{"content":raw}}]}
            with patch.object(pi.HTTP,"open",return_value=io.BytesIO(json.dumps(response).encode())):
                with self.assertRaises(ValueError):
                    pi.select("test")

    def test_benchmark(self):
        lookup = {q:key for key,qs in pi.CASES.items() for q in qs}
        self.assertEqual(len(lookup),12)
        with redirect_stdout(io.StringIO()):
            self.assertTrue(pi.benchmark(0,lookup.get))
            lookup["Hava nasıl?"]="last_fix"
            self.assertFalse(pi.benchmark(0,lookup.get))

    def test_missing_position(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            record = dict(kind="estimate",source="uwb",status="FIX",x_m=8,y_m=3)
            (path/"outputs.jsonl").write_text(json.dumps(record)+"\n"+json.dumps(dict(record,x_m=None)))
            self.assertNotIn("X=",pi.answer("last_fix",path))

    def test_imu(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for ts, expected in [([0,10000000,20000000],"100.00 Hz"),([1,1],"bozuk"),([], "Yeterli")]:
                (path/"inputs.jsonl").write_text("\n".join(json.dumps(dict(kind="imu",acc_g=[0,0,1],gyro_dps=[0,0,0],t_ns=t)) for t in ts))
                self.assertIn(expected,pi.answer("imu_rate",path))

    def test_package(self):
        import tarfile
        with patch("pi_setup.subprocess.run", wraps=pi_setup.subprocess.run) as run:
            # Let tar run normally and intercept only remote commands.
            real = run._mock_wraps
            run.side_effect = lambda cmd,**kwargs: None if cmd[0]=="ssh" else real(cmd,**kwargs)
            pi_setup.deploy("jarvis")
            with tarfile.open(fileobj=io.BytesIO(run.call_args.kwargs["input"])) as archive:
                self.assertEqual(set(archive.getnames()),set(pi_setup.FILES))

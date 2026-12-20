import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from physical_ai import Session, run, summarize_imu, summarize_uwb, summarize_estimates, rows, choose


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)
        self.inputs = [
            {'kind':'imu','t_ns':1,'acc_g':[0,0,1], 'gyro_dps':[0,0,0]},
            {'kind':'imu','t_ns':10_000_001,'acc_g':[0,0,1], 'gyro_dps':[0,0,0]},
            {'kind':'imu','t_ns':20_000_001,'acc_g':[1,2], 'gyro_dps':[0,0,0]},
            {'kind':'uwb','packet':{'ranges':[{'anchor_id':i,'distance_mm':1000,'status':'OK'} for i in (1,2,3)]}},
            {'kind':'uwb','packet':{'ranges':[{'anchor_id':1,'distance_mm':1000,'status':'OK'}, {'anchor_id':1,'distance_mm':1000,'status':'OK'}, {'anchor_id':2,'distance_mm':None,'status':'TIMEOUT'}]}},
        ]
        self.outputs = [{'kind':'estimate','source':'uwb','status':'FIX','x_m':1.2,'y_m':.6,'t_ns':1}, {'kind':'estimate','source':'uwb','status':'NO_FIX','x_m':None,'y_m':None,'t_ns':2}]
        for name, records in [('inputs.jsonl',self.inputs),('outputs.jsonl',self.outputs)]:
            (self.path/name).write_text('\n'.join(map(json.dumps,records)),encoding='utf-8')

    def tearDown(self): self.tmp.cleanup()

    def test_imu(self):
        r=summarize_imu(self.path)
        self.assertEqual(r['valid_samples'],2); self.assertEqual(r['invalid_samples'],1)
        self.assertEqual(r['median_rate_hz'],100); self.assertEqual(r['acc_norm_g_mean'],1)

    def test_uwb(self):
        r=summarize_uwb(self.path)
        self.assertEqual(r['packets'],2); self.assertEqual(r['packets_with_3_or_more_ok_ranges'],1)
        self.assertEqual(r['usable_anchor_count_histogram'],{3:1,1:1})

    def test_missing_anchor_ids(self):
        ranges = [{"status":"OK", "distance_mm":1000, "anchor_id":i}
                  for i in [1, 2, None, "", True, "UNKNOWN"]]
        ranges.append({"status":"OK", "distance_mm":1000})
        (self.path/"inputs.jsonl").write_text(json.dumps({"kind":"uwb","packet":{"ranges":ranges}}))
        self.assertEqual(summarize_uwb(self.path)["usable_anchor_count_histogram"], {2:1})

    def test_estimates(self):
        r=summarize_estimates(self.path)
        self.assertEqual(r['last_record']['status'],'NO_FIX')
        self.assertEqual(r['last_recorded_metric_estimate']['x_m'],1.2)

    @patch('physical_ai.discover_pc',return_value={'status':'OK','devices':[]})
    def test_run(self,_):
        s=Session(self.path); events=[]
        r=run(s,'baseline',None,events.append)
        self.assertEqual([e['tool'] for e in events],['discover','imu_health','uwb_health','estimate_health','finish'])
        self.assertIsNone(r['live_position']); self.assertIsNone(r['rmse_m'])
        self.assertFalse(r['ground_truth_available'])

    @patch('physical_ai.discover_pc',return_value={'status':'UNAVAILABLE'})
    def test_no_sources(self,_):
        s=Session(); self.assertEqual(s.allowed(),['discover'])
        r=run(s,'baseline',None,lambda _:None)
        self.assertEqual(r['status'],'NO_LIVE_METRIC_FIX')

    def test_guard(self):
        s=Session(self.path)
        with self.assertRaises(ValueError): s.call('camera')
        with self.assertRaises(ValueError): s.call('finish')

    def test_corrupt(self):
        p=self.path/'bad.jsonl'; p.write_text('{}\nnope',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'bad.jsonl:2'): list(rows(p))

    @patch('physical_ai._chat',side_effect=[{'message':{'content':'{"tool":"discover","reason":"'}} , {'message':{'content':'{"tool":"discover","reason":"Inspect the available hardware."}'}}])
    def test_model_retry(self,chat):
        s=Session(self.path)
        self.assertEqual(choose(s,'test')['tool'],'discover')
        self.assertEqual(chat.call_count,2)
        self.assertEqual(s.observations,{})

    @patch('physical_ai._chat',return_value={'message':{'content':'{"tool":"camera","reason":"bad"}'}})
    def test_model_invalid_twice(self,chat):
        s=Session(self.path)
        with self.assertRaisesRegex(ValueError,'twice'): choose(s,'test')
        self.assertEqual(chat.call_count,2)
        self.assertEqual(s.observations,{})


if __name__=='__main__': unittest.main()

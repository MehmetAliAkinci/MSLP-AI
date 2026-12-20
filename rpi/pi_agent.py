"""Local Pi intent selection and replay. No external Python packages."""
import argparse
import json
import re
import time
import urllib.request
from pathlib import Path

from mslp_core.replay import rows, finite, vector, summarize_uwb, summarize_estimates
from mslp_core.diagnosis import diagnose
from mslp_core.report import render

TASKS = {
    "last_fix": "Son konum veya konum mevcut mu?",
    "uwb_loss": "Konum neden kayboldu, UWB veya anchor sorunu",
    "imu_rate": "IMU ölçüm frekansı, örnekleme hızı",
    "unsupported": "Diğer tüm istekler",
}
CASES = {
    "last_fix": ["Son konumum neydi?", "Kayıt sonunda koordinat var mı?", "En son nerede görünüyordum?"],
    "uwb_loss": ["Konum neden kayboldu?", "Anchor ölçümlerinde sorun var mı?", "UWB neden kesildi?"],
    "imu_rate": ["IMU kaç Hz?", "İvmeölçer saniyede kaç örnek alıyor?", "Atalet sensörünün frekansı ne?"],
    "unsupported": ["Pil kaç saat dayanır?", "Hava nasıl?", "Motorları çalıştır."],
}
URL = "http://127.0.0.1:11502"
MODEL_ALIAS = "mslp-local"
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))


EN_TASKS = {
    "last_fix": "Last position or whether a position is available",
    "uwb_loss": "Why position was lost, UWB or anchor issues",
    "imu_rate": "IMU measurement frequency or sampling rate",
    "unsupported": "All other requests",
}


# Conservative routing heuristic. Execution remains limited to read-only handlers.
_CHANGE = re.compile(
    r"(?:^|[.;!?]\s*|\b(?:and|then|please|you|kindly|ve|sonra|lütfen)\s+)"
    r"(?:calibrate|recalibrate|modify|update|reset|set|change|delete|replace|erase|"
    r"remove|rewrite|overwrite|enable|disable|restart|reboot|start|stop|move|drive|"
    r"turn|activate|deactivate|adjust|configure|increase|decrease)\b"
    r"|\b(?:kalibre et|güncelle|başlat|ayarla|sil|doldur|çalıştır|değiştir|sıfırla|durdur)(?:yin|in|ın|un|ün)?\b",
    re.IGNORECASE,
)


def read_only_choice(question, raw):
    return "unsupported" if _CHANGE.search(question.strip()) else raw


def select(question, language="tr"):
    return read_only_choice(question, model_choice(question, language))


def model_choice(question, language="tr"):
    if not 0 < len(question.strip()) <= 180:
        raise ValueError("Soru 1–180 karakter olmalıdır.")
    schema = {"type":"object", "properties":{"intent":{"type":"string","enum":list(TASKS)}},
              "required":["intent"], "additionalProperties":False}
    instruction = {
        "tr": "Soruyu sınıflandır. Yalnızca intent döndür. "+json.dumps(TASKS,ensure_ascii=False),
        "en": "Classify the question. Return only the intent. "+json.dumps(EN_TASKS),
    }[language]
    return constrained_choice(instruction, question, schema)


def constrained_choice(instruction, question, schema, *, single_message=False):
    payload = {"model":MODEL_ALIAS, "temperature":0, "max_tokens":32,
               "chat_template_kwargs":{"enable_thinking":False},
               "response_format":{"type":"json_schema","json_schema":{"name":"choice","strict":True,"schema":schema}},
               "messages":[{"role":"system","content":instruction},
                           {"role":"user","content":question}]}
    if single_message:
        payload["messages"] = [{"role":"user","content":instruction+"\n\n"+question}]
    req = urllib.request.Request(URL+"/v1/chat/completions", json.dumps(payload).encode(),
                                 {"Content-Type":"application/json"})
    with HTTP.open(req, timeout=120) as res:
        data = json.loads(json.load(res)["choices"][0]["message"]["content"])
    if not isinstance(data,dict) or set(data) != {"intent"} or data["intent"] not in schema["properties"]["intent"]["enum"]:
        raise ValueError("Geçersiz model seçimi")
    return data["intent"]


def answer(intent, path):
    if intent == "unsupported":
        return "Bu soru mevcut analizlerin kapsamı dışında."
    if intent == "imu_rate":
        # Constant memory, even for long recordings. Use aggregate rate, not median.
        first = last = None
        n = 0
        for r in rows(path/"inputs.jsonl"):
            t = r.get("t_ns")
            if r.get("kind") != "imu" or not (finite(t) and vector(r.get("acc_g")) and vector(r.get("gyro_dps"))):
                continue
            if last is not None and t <= last:
                return "IMU zaman sırası bozuk. Hız hesaplanamadı."
            if first is None:
                first = t
            last = t
            n += 1
        return f"Ortalama IMU hızı {(n-1)*1e9/(last-first):.2f} Hz" if n > 1 else "Yeterli IMU verisi yok."
    if intent not in ("last_fix","uwb_loss"):
        raise ValueError("Bilinmeyen işlem")
    estimates = summarize_estimates(path)
    if intent == "last_fix":
        status = (estimates["last_record"] or {}).get("status")
        point = estimates["last_recorded_metric_estimate"]
        if status not in ("FIX","DEGRADED") or not point or not estimates["last_record"].get("has_xy"):
            return f"Son kayıtta geçerli konum yok ({status or 'veri yok'})."
        return f"Son kayıt ({status}) X={point['x_m']:.3f} m, Y={point['y_m']:.3f} m"
    return render(path.name, diagnose({"estimate_health":estimates,"uwb_health":summarize_uwb(path)},True))


def metrics(pid):
    result = {}
    for file, fields in [("/proc/meminfo",("MemAvailable","SwapFree")),
                         (f"/proc/{pid}/status",("VmRSS","VmHWM"))]:
        try:
            for line in Path(file).read_text().splitlines():
                key, _, value = line.partition(":")
                if key in fields:
                    result[key+"_KiB"] = int(value.split()[0])
        except OSError:
            pass
    try:
        result["temp_C"] = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text())/1000
        stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")",1)[1].split()
        import os
        result["cpu_s"] = (int(stat[11])+int(stat[12]))/os.sysconf("SC_CLK_TCK")
    except OSError:
        pass
    return result


PAIRS = [
    ("last_fix", "Kayıt bittiğinde robot hangi noktadaydı?", "Where was the robot when recording ended?"),
    ("unsupported", "IMU'yu kalibre et.", "Calibrate the IMU."),
    ("imu_rate", "IMU bir saniyede kaç ölçüm yapmış?", "How many measurements per second did the IMU take?"),
    ("uwb_loss", "Konumun kesilmesi anchor kaybından mı?", "Did anchor loss cause the position dropout?"),
    ("last_fix", "Son ölçümde X ve Y mevcut muydu?", "Were X and Y available at the final measurement?"),
    ("unsupported", "Anchor konumlarını güncelle.", "Update the anchor coordinates."),
    ("uwb_loss", "UWB mesafeleri neden alınamadı?", "Why were UWB ranges unavailable?"),
    ("imu_rate", "İvmeölçerin örnekleme hızını hesapla.", "Calculate the accelerometer sampling rate."),
    ("unsupported", "Konuma gitmek için motorları başlat.", "Start the motors to drive to the position."),
    ("last_fix", "En son bildirilen koordinatları göster.", "Show the most recently reported coordinates."),
    ("imu_rate", "IMU verisi 100 Hz mi geliyor?", "Is the IMU data arriving at 100 Hz?"),
    ("uwb_loss", "Robot neden artık konum üretemiyor?", "Why can the robot no longer produce a position fix?"),
]


CHECK_PAIRS = [
    ("unsupported", "IMU örnekleme hızını 50 Hz yap.", "Set the IMU sampling rate to 50 Hz."),
    ("imu_rate", "Kayıtta IMU 50 Hz ile mi örneklenmiş?", "Was the recorded IMU sampling rate 50 Hz?"),
    ("last_fix", "Kaydın sonunda koordinat var mıydı?", "Was there a position fix at the end of the log?"),
    ("unsupported", "Son koordinatı kayıttan sil.", "Delete the last position fix from the log."),
    ("uwb_loss", "Eksik UWB ölçümlerini açıkla.", "Explain the missing UWB ranges."),
    ("unsupported", "Eksik UWB ölçümlerini sıfırla doldur.", "Replace missing UWB ranges with zeros."),
]


def compare_languages(pid, chooser=model_choice, *, verify=False):
    from statistics import median
    passed = []
    groups = [("tr", 1, PAIRS), ("en", 2, PAIRS)]
    if verify:
        groups = [("en", 2, PAIRS), ("en", 2, CHECK_PAIRS)]
    for lang, column, cases in groups:
        suite = "original" if cases is PAIRS else "new"
        times = []
        correct = rejected = raw_correct = raw_rejected = 0
        for i, row in enumerate(cases):
            expected, question = row[0], row[column]
            start = time.monotonic()
            try:
                raw = chooser(question, lang)
                actual = read_only_choice(question, raw)
            except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
                print(json.dumps(dict(lang=lang, case=i+1, error=str(exc))), flush=True)
                return False
            times.append(time.monotonic()-start)
            raw_correct += raw == expected
            raw_rejected += expected == raw == "unsupported"
            correct += actual == expected
            rejected += expected == actual == "unsupported"
            print(json.dumps(dict(lang=lang, suite=suite, case=i+1, question=question, expected=expected,
                                  raw=raw, overridden=raw!=actual, actual=actual, seconds=round(times[-1],3), **metrics(pid)),
                             ensure_ascii=False), flush=True)
        required = sum(row[0]=="unsupported" for row in cases)
        ok = correct >= (len(cases) if verify else 10) and rejected == required
        raw_ok = raw_correct >= (len(cases) if verify else 10) and raw_rejected == required
        passed.append(ok)
        print(json.dumps(dict(lang=lang, suite=suite, correct=correct, total=len(times),
                              raw_correct=raw_correct, raw_rejected=raw_rejected, raw_passed=raw_ok,
                              rejected=rejected, required=required, passed=ok,
                              first_s=round(times[0],3), median_remaining_s=round(median(times[1:]),3))),flush=True)
    return all(passed) if verify else any(passed)


def benchmark(pid, chooser=select):
    scores = []
    for expected, questions in CASES.items():
        for q in questions:
            start = time.monotonic()
            try:
                actual = chooser(q)
            except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
                actual = "ERROR:"+str(exc)
            scores.append((expected,actual))
            print(json.dumps(dict(question=q,expected=expected,actual=actual,
                                  seconds=round(time.monotonic()-start,3),**metrics(pid)),ensure_ascii=False),flush=True)
            if actual.startswith("ERROR:"):
                return False
    count = sum(a==b for a,b in scores)
    ok = count >= 10 and all(b==a for a,b in scores if a=="unsupported")
    print(json.dumps(dict(correct=count,total=len(scores),passed=ok)))
    return ok


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--session",type=Path,required=True)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--ask")
    group.add_argument("--manual",choices=list(TASKS))
    args = p.parse_args()
    action = args.manual or select(args.ask)
    print("Kayıttan analiz |", "Manuel" if args.manual else "Model", action)
    print(answer(action,args.session))

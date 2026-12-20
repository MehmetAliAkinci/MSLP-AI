"""Model providers and the choice of where to run a task.

A provider takes messages and a JSON schema and returns parsed JSON. Nothing is sent outside the Pi and
the paired PC: endpoints must be loopback addresses (the PC is reached through the SSH tunnel).
"""
import json
import time
import urllib.parse
import urllib.request

HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a proxy


class Unavailable(RuntimeError):
    pass


def local_url(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "http" or parts.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError("Model endpoints must be loopback addresses")
    return url.rstrip("/")


def call(url, body=None, token=None, timeout=5):
    headers = {"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})}
    req = urllib.request.Request(url, None if body is None else json.dumps(body).encode(), headers)
    with HTTP.open(req, timeout=timeout) as res:
        return json.load(res)


class Provider:
    """location: where it runs. expected_s: first guess per task, replaced by measured times."""
    name = location = "none"
    expected_s = {}
    capability = 0  # larger models get harder tasks first

    def ready(self):
        return False, "not configured"

    def ask(self, messages, schema, max_tokens):
        raise Unavailable("not configured")


class OpenAICompatible(Provider):
    """llama.cpp server, Ollama /v1 or another local server with the same interface."""

    def __init__(self, url, model, location="this device", token=None, capability=1, expected_s=None, timeout=120):
        self.url, self.model, self.location, self.token = local_url(url), model, location, token
        self.name, self.capability, self.expected_s, self.timeout = model, capability, expected_s or {}, timeout

    def ready(self):
        try:
            names = [m.get("id") for m in call(self.url + "/v1/models", token=self.token, timeout=2).get("data", [])]
            return (True, "answering") if self.model in names else (False, f"model {self.model} is not loaded")
        except (OSError, ValueError, AttributeError) as exc:
            return False, f"not reachable ({type(exc).__name__})"

    def ask(self, messages, schema, max_tokens):
        data = call(self.url + "/v1/chat/completions", {
            "model": self.model, "messages": messages, "temperature": 0, "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {"type": "json_schema", "json_schema": {"name": "reply", "strict": True, "schema": schema}}},
            self.token, self.timeout)
        return json.loads(data["choices"][0]["message"]["content"])


class Ollama(Provider):
    """Native Ollama interface, which can switch off thinking and unload the model by itself."""

    def __init__(self, url, model, location="this device", capability=2, expected_s=None, timeout=180, keep_alive="2m"):
        self.url, self.model, self.location, self.keep_alive = local_url(url), model, location, keep_alive
        self.name, self.capability, self.expected_s, self.timeout = model, capability, expected_s or {}, timeout

    def ready(self):
        try:
            names = [m.get("name") for m in call(self.url + "/api/tags", timeout=2).get("models", [])]
            return (True, "answering") if self.model in names else (False, f"model {self.model} is not installed")
        except (OSError, ValueError, AttributeError) as exc:
            return False, f"not reachable ({type(exc).__name__})"

    def ask(self, messages, schema, max_tokens):
        data = call(self.url + "/api/chat", {"model": self.model, "messages": messages, "stream": False, "think": False,
                    "format": schema, "keep_alive": self.keep_alive,
                    "options": {"temperature": 0, "num_ctx": 4096, "num_predict": max_tokens}}, timeout=self.timeout)
        return json.loads(data["message"]["content"])


class PairedPC(Provider):
    """The Windows helper (pc_compute.py) through the SSH tunnel. It offers a model and fast evaluation."""
    location, capability, expected_s = "Windows PC", 2, {"propose": 20, "interpret": 8}

    def __init__(self, link):
        """link() returns {"port": ..., "token": ...} or None. It is read each time, so the PC can come and go."""
        self.link, self.name, self.info, self.checked = link, "paired PC", {}, -1e9

    def _call(self, path, body=None, timeout=5):
        link = self.link()
        if not link:
            raise Unavailable("no PC is paired")
        return call(f"http://127.0.0.1:{int(link['port'])}{path}", body, link["token"], timeout)

    def ready(self, need="model"):
        if time.monotonic() - self.checked > 15:
            try:
                self.info = self._call("/health", timeout=3)
            except (Unavailable, OSError, ValueError, KeyError, TypeError) as exc:
                self.info = {"error": str(exc) if isinstance(exc, Unavailable) else f"not reachable ({type(exc).__name__})"}
            self.checked = time.monotonic()
            self.name = self.info.get("model") or "paired PC"
        if "error" in self.info:
            return False, self.info["error"]
        if self.info.get("busy"):
            return False, "PC is busy: " + str(self.info["busy"])
        if need == "model" and not self.info.get("model"):
            return False, "PC has no local model"
        return True, "answering"

    def failed(self):
        self.checked = -1e9

    def ask(self, messages, schema, max_tokens):
        try:
            return self._call("/chat", {"messages": messages, "schema": schema, "max_tokens": max_tokens}, 240)["reply"]
        except BaseException:
            self.failed()
            raise

    def evaluate(self, body):
        try:
            return self._call("/evaluate", body, 300)
        except BaseException:
            self.failed()
            raise


class OnDemandPi(Provider):
    """The assistant's existing llama.cpp loader. It loads a cached model for one request and unloads it."""
    location, capability, expected_s = "Raspberry Pi", 1, {"propose": 240, "interpret": 85, "filter_hint": 85}

    def __init__(self, llm, tier):
        self.llm, self.tier, self.name = llm, tier, "Qwen3 on demand"

    def ready(self):
        if not getattr(self.llm, "enabled", False) or not hasattr(self.llm, "ask_json"):
            return False, "switched off"
        tier = self.tier()
        return (True, "resources allow Qwen3 " + tier + "B") if tier in ("1.7", "0.6") else (False, "too little free memory, CPU or cooling")

    def ask(self, messages, schema, max_tokens):
        reply = self.llm.ask_json(messages, schema, max_tokens)
        self.name = self.llm.label
        return reply


class Router:
    """Choose a provider from readiness, capability and expected time. Rules are the last resort, never an error."""

    # task: (needed capability, longest useful time in s)
    TASKS = {"interpret": (1, 180), "propose": (2, 120), "filter_hint": (1, 120), "motion_hint": (1, 120)}

    def __init__(self, providers, store=None):
        self.providers, self.store = list(providers), store

    def choose(self, task):
        needed, longest = self.TASKS[task]
        options, notes = [], []
        for p in self.providers:
            ok, why = p.ready()
            expected = (self.store.latency(p.name, task) if self.store else None) or p.expected_s.get(task, 30)
            if not ok:
                notes.append(f"{p.location}: {why}")
            elif expected > longest:
                notes.append(f"{p.location}: expected {expected:.0f} s is over the {longest} s limit")
            elif p.capability < needed:
                notes.append(f"{p.location}: model is too small for this task")
            else:
                options.append((expected, -p.capability, len(options), p))
        if not options:
            return None, "Rules only. " + "; ".join(notes)
        expected, _, _, p = min(options)
        return p, f"{p.location} with {p.name}, expected {expected:.0f} s" + ("; " + "; ".join(notes) if notes else "")

    def ask(self, task, messages, schema, max_tokens, goal_id=None):
        """(reply or None, provider name, location, reason). A failed provider gives None so rules take over."""
        p, why = self.choose(task)
        if p is None:
            return None, "rules", "this device", why
        start, ok, detail = time.monotonic(), False, why
        try:
            reply = p.ask(messages, schema, max_tokens)
            ok = isinstance(reply, dict)
            detail = why if ok else "reply was not an object"
            return (reply if ok else None), p.name, p.location, detail
        except (OSError, ValueError, KeyError, IndexError, TypeError, Unavailable) as exc:
            detail = f"{type(exc).__name__}: {exc}"
            return None, p.name, p.location, "Model call failed, rules used. " + detail[:200]
        except RuntimeError as exc:
            if type(exc).__name__ == "Cancelled":
                detail = "cancelled"
                raise
            detail = str(exc)
            return None, p.name, p.location, "Model call failed, rules used. " + detail[:200]
        finally:
            if self.store:
                self.store.model_call(goal_id, task, p.name, p.location, ok, time.monotonic() - start, detail)


class Evaluator:
    """Candidate evaluation on the PC when it is worth the transfer, otherwise here. Results are identical."""
    WORTH = 400_000  # rows touched; below this the Pi needs only a few seconds

    def __init__(self, pc, local):
        self.pc, self.local, self.used = pc, local, {}

    @property
    def name(self):
        return ", ".join(f"{k} ({v} evaluations)" for k, v in self.used.items()) or self.local.name

    def evaluate(self, rows, targets, horizon_s, texts):
        work = len(targets) * len(texts) * min(len(rows), 720) // 2
        if self.pc and work > self.WORTH and self.pc.ready("evaluate")[0]:
            try:
                out = self.pc.evaluate({"rows": [[r.t, r.v, r.s, r.n, r.temp] for r in rows], "targets": list(targets),
                                        "horizon_s": horizon_s, "solutions": list(texts)})["results"]
                if set(out) == set(texts) and all(len(v["errors"]) == len(targets) for v in out.values()):
                    self.used[self.pc.location] = self.used.get(self.pc.location, 0) + len(texts)
                    return {t: out[t] for t in texts}
            except (OSError, ValueError, KeyError, TypeError, Unavailable):
                pass  # the PC went away: continue here
        self.local.check()
        out = self.local.evaluate(rows, targets, horizon_s, texts)
        self.used[self.local.name] = self.used.get(self.local.name, 0) + len(texts)
        return out

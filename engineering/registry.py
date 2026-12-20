"""Engineering tools with declared inputs, outputs, cost, permission and checks.

The planner only knows this registry. A tool says which evidence it needs and provides, for example
needs ("dataset:*",) and provides "noise:*", where * is the measured quantity. A new sensor or method
is supported by registering tools, not by editing the planner.
"""
import time
from dataclasses import dataclass, field

READ_DEVICE, COMPUTE, WRITE_PROJECT = "read_only_device", "compute", "write_project_data"
PERMITTED = (READ_DEVICE, COMPUTE, WRITE_PROJECT)  # nothing here may configure or move hardware


class Wait(Exception):
    """The tool cannot finish yet. state is the goal state to show while waiting."""

    def __init__(self, reason, state="WAITING_FOR_DATA", seconds=300):
        super().__init__(reason)
        self.reason, self.state, self.seconds = reason, state, seconds


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    provides: str
    run: object                           # run(ctx, quantity) -> dict with at least the output keys
    outputs: tuple                        # required keys of the result
    needs: tuple = ()
    inputs: dict = field(default_factory=dict)
    hardware: tuple = ()
    resources: dict = field(default_factory=dict)   # {"ram_mib": 50, "cpu": "light" or "heavy"}
    preconditions: object = lambda ctx, quantity: None   # reason it cannot run, or None
    duration_s: float = 1
    timeout_s: float = 60
    failures: tuple = ()
    side_effects: str = "none"
    permission: str = COMPUTE
    validate: object = lambda output: None  # reason the output is not acceptable, or None
    experiment: bool = False              # recorded as an experiment and counted against the budget
    partial: bool = False                 # can still run when something it needs is blocked
    valid_s: float = None                 # how long the evidence stays current, None = no limit

    def describe(self):
        return {k: getattr(self, k) for k in ("name", "description", "inputs", "outputs", "needs", "provides", "hardware", "resources",
                                              "duration_s", "timeout_s", "failures", "side_effects", "permission")}


class Registry:
    def __init__(self, tools=()):
        self.tools = {}
        for t in tools:
            self.register(t)

    def register(self, tool):
        if tool.name in self.tools or any(t.provides == tool.provides for t in self.tools.values()):
            raise ValueError(f"{tool.name}: name or evidence already registered")
        if tool.permission not in PERMITTED:
            raise ValueError(f"{tool.name}: permission {tool.permission} is not allowed")
        self.tools[tool.name] = tool

    def provider(self, evidence):
        """The tool that can supply this evidence, and the quantity it is for."""
        base, _, quantity = evidence.partition(":")
        return next(((t, quantity or None) for t in self.tools.values()
                     if t.provides == (base + ":*" if quantity else base)), (None, quantity or None))

    def needs(self, evidence):
        tool, quantity = self.provider(evidence)
        return [n.replace("*", quantity or "") for n in tool.needs] if tool else []

    def plan(self, wanted):
        """Evidence in the order it can be collected, derived backwards from what the goal needs."""
        order, missing, open_ = [], [], set()

        def visit(key):
            if key in order or key in missing:
                return
            if key in open_:
                raise ValueError(f"Circular evidence dependency at {key}")
            tool, _ = self.provider(key)
            if tool is None:
                missing.append(key)
                return
            open_.add(key)
            for need in self.needs(key):
                visit(need)
            open_.discard(key)
            order.append(key)

        for key in wanted:
            visit(key)
        return order, missing

    def execute(self, tool, ctx, quantity):
        """Run one tool. Every outcome except OK carries a reason, and Wait and cancellation pass through."""
        start = time.monotonic()

        def record(outcome, reason=None, output=None):
            return {"tool": tool.name, "outcome": outcome, "reason": reason, "output": output,
                    "duration_s": round(time.monotonic() - start, 2)}
        allowed = tool.inputs.get("quantity")
        if allowed and quantity not in allowed:
            return record("REFUSED", f"quantity {quantity} is not one of {list(allowed)}")
        why = tool.preconditions(ctx, quantity)
        if why:
            return record("BLOCKED", why)
        ctx.deadline = start + tool.timeout_s
        try:
            output = tool.run(ctx, quantity)
        except TimeoutError as exc:
            return record("TIMEOUT", str(exc) or f"more than {tool.timeout_s} s")
        except (OSError, ValueError, KeyError, TypeError, ArithmeticError) as exc:
            return record("FAILED", f"{type(exc).__name__}: {exc}"[:300])
        finally:
            ctx.deadline = None
        missing = [k for k in tool.outputs if k not in output]
        why = f"missing output {missing}" if missing else tool.validate(output)
        return record("INVALID_OUTPUT", why, output) if why else record("OK", None, output)

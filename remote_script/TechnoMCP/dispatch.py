# Request routing + main-thread hop.
# Live's API is not thread-safe: every LOM access must run on the main thread.
import queue
import traceback

from . import named_ops
from .resolver import op_call, op_get, op_info, op_set


def _run_on_main(cs, fn, timeout):
    """Schedule fn on Live's main thread, block until it returns."""
    result_q = queue.Queue(maxsize=1)

    def task():
        try:
            result_q.put({"ok": True, "value": fn()})
        except Exception as e:
            result_q.put({"ok": False, "error": str(e), "trace": traceback.format_exc()})

    try:
        cs.schedule_message(0, task)
    except AssertionError:
        # already on the main thread
        task()

    try:
        outcome = result_q.get(timeout=timeout)
    except queue.Empty:
        raise RuntimeError("main-thread timeout after %ss (Live busy or hung)" % timeout)
    if not outcome["ok"]:
        raise RuntimeError(outcome["error"] + "\n" + outcome.get("trace", ""))
    return outcome["value"]


def handle_request(cs, request):
    op = request.get("op")

    # ping needs no LOM access — answers even if Live's main thread is busy
    if op == "ping":
        return {"pong": True}

    timeout = float(request.get("timeout", 15.0))

    def work():
        song = cs.song()
        if op == "get":
            return op_get(cs, song, request["path"], int(request.get("depth", 1)))
        if op == "set":
            return op_set(cs, song, request["path"], request["value"])
        if op == "call":
            return op_call(cs, song, request["path"], request.get("args", []))
        if op == "info":
            return op_info(cs, song, request["path"])
        if op == "named":
            return named_ops.dispatch(cs, song, request["name"], request.get("params", {}))
        raise ValueError("unknown op: %r" % op)

    return _run_on_main(cs, work, timeout)

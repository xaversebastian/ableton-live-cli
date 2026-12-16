# Generic Live Object Model resolver.
# Path syntax: dot-separated, numeric segments are list indices.
#   song.tempo
#   song.tracks.3.name
#   song.tracks.3.mixer_device.sends.0.value
# Roots: song, app, view.
# A segment that starts with "_" is refused: LOM attributes never do, and
# `__class__` / `__globals__` would reach arbitrary Python in Live's process.
# Every path, every {"$ref": ...} and every set/call target runs through
# resolve(), so the check lives only there.
# A set value or call argument of the form {"$ref": "<path>"} is replaced by
# the LOM object at that path, for setters and methods that want a Live
# object (RoutingType, DeviceParameter, Clip) instead of a plain value.
import Live

ROOTS = ("song", "app", "view")


def _root(cs, song, name):
    if name == "song":
        return song
    if name == "app":
        return Live.Application.get_application()
    if name == "view":
        return song.view
    raise ValueError("unknown root %r — use one of %s" % (name, ", ".join(ROOTS)))


def resolve(cs, song, path):
    """Walk an LOM path. Returns (parent, last_segment, current)."""
    parts = [p for p in path.split(".") if p != ""]
    if not parts:
        raise ValueError("empty path")
    cur = _root(cs, song, parts[0])
    parent, last = None, None
    for seg in parts[1:]:
        if seg.startswith("_"):
            raise ValueError("path segment %r not allowed: segments starting with '_' are not part of the LOM" % seg)
        parent, last = cur, seg
        if seg.lstrip("-").isdigit():
            cur = cur[int(seg)]
        else:
            cur = getattr(cur, seg)
    return parent, last, cur


def _arg(cs, song, value):
    if isinstance(value, dict) and set(value) == {"$ref"}:
        return resolve(cs, song, value["$ref"])[2]
    return value


def _serialize(obj, depth=1):
    """JSON-safe view of an LOM value. LOM objects collapse to identity stubs."""
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    # list-like LOM collections (tracks, devices, clip_slots, ...)
    if not isinstance(obj, (str, bytes)):
        try:
            items = list(obj)
        except TypeError:
            items = None
        if items is not None:
            if depth <= 0:
                return {"__list__": True, "len": len(items)}
            return [_serialize(x, depth - 1) for x in items]
    return _stub(obj)


def _stub(obj):
    stub = {"__lom__": type(obj).__name__}
    for attr in ("name", "index"):
        try:
            v = getattr(obj, attr)
            if isinstance(v, (str, int, float, bool)):
                stub[attr] = v
        except Exception:
            pass
    return stub


def op_get(cs, song, path, depth=1):
    _, _, cur = resolve(cs, song, path)
    return _serialize(cur, depth)


def op_set(cs, song, path, value):
    parent, last, _ = resolve(cs, song, path)
    value = _arg(cs, song, value)
    if parent is None:
        raise ValueError("cannot set a root object")
    if last.lstrip("-").isdigit():
        raise ValueError("cannot set a list index directly: " + path)
    try:
        setattr(parent, last, value)
    except TypeError:
        # Live frequently insists on float
        setattr(parent, last, float(value))
    return {"set": path, "value": _serialize(value, depth=0)}


def op_call(cs, song, path, args):
    _, _, fn = resolve(cs, song, path)
    if not callable(fn):
        raise ValueError(path + " is not callable")
    return _serialize(fn(*[_arg(cs, song, a) for a in (args or [])]), depth=1)


def op_info(cs, song, path):
    _, _, cur = resolve(cs, song, path)
    members = sorted(n for n in dir(cur) if not n.startswith("_"))
    return {"type": type(cur).__name__, "repr": repr(cur)[:500], "members": members}

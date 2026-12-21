"""Path containment: every file the director or the API touches on behalf of a request must resolve inside
its base directory. Scene ids and job ids are validated up front; this is the second line of defence."""
import os

from .errors import DirectorError, issue


def inside(base, path):
    """True when `path` resolves (symlinks included) to `base` itself or somewhere below it."""
    b = os.path.realpath(base)
    p = os.path.realpath(path)
    return p == b or p.startswith(b.rstrip(os.sep) + os.sep)


def safe_join(base, *parts, what="path"):
    """os.path.join that refuses to leave `base`. Raises DirectorError(E_UNSAFE_PATH)."""
    p = os.path.join(base, *[str(x) for x in parts])
    if not parts or not inside(base, p) or os.path.realpath(p) == os.path.realpath(base):
        raise DirectorError([issue("E_UNSAFE_PATH", f"{what} {'/'.join(map(str, parts))!r} resolves outside "
                                   f"its base directory", what,
                                   {"use": "ids made of a-z, 0-9, '_' and '-' only (no '/', '..')"})])
    return p

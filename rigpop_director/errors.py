"""Machine-readable errors. Every problem an agent can hit comes back as a dict it can act on:

    {"code": "E_UNKNOWN_STYLE", "severity": "error", "path": "style", "message": "...",
     "fix": {"set": {"style": "rigpop-pop"}}, "docs": "SKILL.md#styles"}

`fix` is always concrete: a value to set, a list to pick from, or a rewritten field.
"""


class DirectorError(Exception):
    def __init__(self, issues):
        self.issues = issues if isinstance(issues, list) else [issues]
        super().__init__("; ".join(f"{i['code']}: {i['message']}" for i in self.issues))

    def to_dict(self):
        return {"ok": False, "errors": [i for i in self.issues if i.get("severity") == "error"],
                "warnings": [i for i in self.issues if i.get("severity") != "error"]}


def issue(code, message, path=None, fix=None, severity="error", docs=None):
    d = {"code": code, "severity": severity, "message": message}
    if path is not None:
        d["path"] = path
    if fix is not None:
        d["fix"] = fix
    if docs:
        d["docs"] = docs
    return d

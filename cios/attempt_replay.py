"""Compare ordered callback evidence to an explicit, reviewed (or explicitly previewed) path."""
class Attempts:
    def __init__(self, baseline, on_close=None):
        self.on_close = on_close
        self.path = baseline["path"]
        self.branches = baseline["branches"]
        self.values = baseline["values"]
        self.rows = []
        self.current = None
        self.total = 0
        self.seen_terminal = False

    def begin(self, partial, point):
        self.total += 1
        self.current = dict(index=self.total,partial=partial,start=point,last=point,next=0,
                            deviation=None,terminal=None,cancel=None,cancelResult=None,outcome="open",
                            trail=[],count=0,nodes={})
        self.seen_terminal = False

    def close(self, outcome, terminal=None):
        a = self.current
        a["outcome"] = outcome
        a["terminal"] = terminal
        if self.on_close:
            self.on_close(a)
        elif len(self.rows)<128:
            self.rows.append(a)
        self.current = None
        self.seen_terminal = terminal is not None

    def add(self, symbol, row, body):
        if symbol not in self.path and symbol not in self.branches:
            return
        role = self.branches.get(symbol)
        point = {**row, "event":symbol}
        if symbol == self.path[0]:
            if self.current:
                self.close("next-start")
            self.begin(False,point)
        elif self.current is None:
            # A return, cancel or repeated terminal after an observed endpoint is not a fresh start.
            if self.seen_terminal or (role=="cancel" and body.split()[1:2] != ["enter"]):
                return
            self.begin(True,point)
        a = self.current
        a["last"] = point
        a["count"] += 1
        if len(a["trail"]) < 24:
            a["trail"].append(point)
        expected = self.path[a["next"]] if a["next"] < len(self.path) else None
        point["expected"] = expected
        reason = None
        if role:
            reason = role
            if role == "cancel":
                a["cancel"] = a["cancel"] or point
                if row["result"] is not None:
                    a["cancelResult"] = point
        else:
            position = self.path.index(symbol)
            if position > a["next"]:
                reason = "gap"
            elif position < a["next"]:
                reason = "repeat"
            a["next"] = max(a["next"],position+1)
            if row["result"] == "false" or (symbol in self.values and row["result"] != self.values[symbol]):
                reason = "result"
            if any(c["code"] != "0" for c in row["codes"]):
                reason = "code"
        point["reason"] = reason
        node = a["nodes"].setdefault(symbol, {"first":point,"count":0,"issue":None, "after":expected})
        node["count"] += 1
        if reason and not role and not node["issue"]:
            node["issue"] = {"reason":reason,"point":point}
        if reason and not a["deviation"]:
            a["deviation"] = dict(point=point,reason=reason,expected=expected, expectedResult=self.values.get(symbol))
        if role == "stop":
            self.close("stop",point)
        elif symbol == self.path[-1]:
            self.close("end-result" if reason in ("code","result") else "complete",point)

    def finish(self):
        if self.current:
            self.close("eof")
        return {"total":self.total,"runs":self.rows}

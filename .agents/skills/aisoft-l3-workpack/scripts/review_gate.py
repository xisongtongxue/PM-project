"""Local task review ledger. Verifies workflow order, not user identity."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from datetime import datetime, timezone

STAGES = {
    "major-gui": ["requirements", "direction", "prototype", "start"],
    "major": ["requirements", "start"],
    "iteration-gui": ["direction", "combined"],
    "iteration": ["start"],
    "fix": ["direct"],
}
CHOICES = {
    "requirements": {"确认需求", "确认需求范围"},
    "direction": {"确认设计方向", "确认界面方向"},
    "prototype": {"确认原型", "界面可以", "确认界面"},
    "start": {"确认开工", "确认方案，开始开发", "确认方案，开始实施", "开始开发", "批准开工"},
    "combined": {"确认原型和方案，开始开发", "确认界面和方案，开始开发"},
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def advance(state, version, op, args):
    require(version.strip() and all(a.strip() for a in args), "请提供完整的任务版本与依据")
    if op == "init":
        mode, = args
        require(not state and mode in STAGES, "任务已存在或类型不正确")
        state.update(version=version, versions=[version], mode=mode, pending=[],
                     shown=None, approved=[], used=[], paused=False)
        return
    require(state and version == state["version"], "任务未初始化或版本已失效")
    if op == "pause":
        state["paused"] = True
        return
    if op == "resume":
        source, reply = args
        require(state["paused"] and source not in state["used"], "需要新的用户恢复指令")
        require(reply in {"继续当前任务", "恢复当前任务", "恢复执行"}, "请明确恢复当前任务")
        state["paused"] = False
        state["used"].append(source)
        return
    require(not state["paused"], "任务已暂停")
    stages = STAGES[state["mode"]]
    if op == "revise":
        new, mode, reason, *keep = args
        require(new not in state["versions"] and mode in STAGES, "请使用新版本和有效任务类型")
        count = 0
        if keep:
            first_changed, = keep
            require(mode == state["mode"] and first_changed in stages, "无效的变更阶段")
            count = stages.index(first_changed)
            require(count <= len(state["approved"]), "不能跳过未确认阶段")
        state["versions"].append(new)
        state.update(version=new, mode=mode, shown=None, approved=state["approved"][:count])
        return
    if op == "ask":
        require(args and len(set(args)) == len(args) and not set(args) & set(state["pending"]),
                "必答问题缺失或重复")
        state["pending"].extend(args)
        state["shown"] = None
        if state["approved"] == stages:
            state["approved"].pop()
        return
    if op == "answer":
        question, source, reply = args
        require(question in state["pending"], "没有这项待答问题")
        state["pending"].remove(question)
        state["used"].append(source)
        return
    require(not state["pending"], "仍有必答问题")
    next_stage = stages[len(state["approved"]):][:1]
    if op == "check":
        purpose, = args
        allowed = {"develop": [], "direction": ["direction"], "prototype": ["prototype"]}
        if state["mode"] == "iteration-gui":
            allowed["prototype"] = ["combined"]
        require(purpose in allowed and next_stage == allowed[purpose] and not state["shown"],
                "本阶段尚未获准，停止并等待")
        return
    if op == "show":
        stage, artifact = args
        require(next_stage == [stage] and stage != "direct" and not state["shown"],
                "阶段不符或仍在等待，修改评审稿请升版")
        state["shown"] = artifact
        return
    if op == "direct":
        source, reply, rule = args
        require(next_stage == ["direct"], "直修仅适用于明确指派且项目允许的小缺陷")
        stage = "direct"
    elif op == "approve":
        stage, source, reply = args
        require(next_stage == [stage] and state["shown"], "先展示本阶段评审稿并等待回复")
        require(reply.strip().rstrip("。！!") in CHOICES.get(stage, set()),
                "请核实本阶段明确选择，不能推断或代用户确认")
    else:
        raise ValueError("未知操作")
    require(source not in state["used"], "不能复用另一阶段的回复")
    state["used"].append(source)
    state["approved"].append(stage)
    state["shown"] = None


def execute(task, version, op, args):
    require(task.strip(), "缺少任务标识")
    common = subprocess.check_output(["git", "rev-parse", "--git-common-dir"], text=True).strip()
    folder = Path(common).resolve() / "aisoft-l3"
    filename = hashlib.sha256(task.encode()).hexdigest() + ".json"
    path = folder / filename
    writing = op not in {"status", "check"}
    if writing:
        folder.mkdir(exist_ok=True)
    lock = path.with_suffix(".lock")
    if writing:
        lock.touch(exist_ok=False)
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"task": task, "events": []}
        require(data["task"] == task and isinstance(data["events"], list), "任务记录不匹配")
        state = {}
        for event in data["events"]:
            advance(state, event["version"], event["op"], event["args"])
        if op == "status":
            require(state and state["version"] == version, "任务未初始化或版本不符")
        else:
            advance(state, version, op, args)
        if writing:
            data["events"].append(dict(version=version, op=op, args=args,
                                       time=datetime.now(timezone.utc).isoformat()))
            with tempfile.NamedTemporaryFile(mode="w", dir=folder, encoding="utf-8", delete=False) as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(f.name, path)
        stages = STAGES[state["mode"]]
        return dict(task=task, version=state["version"], mode=state["mode"],
                    pending=state["pending"], paused=state["paused"], shown=state["shown"],
                    approved=state["approved"], remaining=stages[len(state["approved"]):],
                    checked=args[0] if op == "check" else None)
    finally:
        if writing:
            lock.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task")
    parser.add_argument("version")
    parser.add_argument("operation")
    parser.add_argument("args", nargs="*")
    a = parser.parse_args()
    try:
        print(json.dumps(execute(a.task, a.version, a.operation, a.args), ensure_ascii=False))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, subprocess.CalledProcessError) as exc:
        print(json.dumps({"blocked": True, "reason": str(exc)}, ensure_ascii=False))
        raise SystemExit(2)

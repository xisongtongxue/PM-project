"""Preview or finish one merged GitHub PR from the primary checkout."""
import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Optional
from urllib.parse import quote


def run(*args, cwd=None):
    result = subprocess.run(args, cwd=cwd, capture_output=True, encoding="utf-8")
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"{args[0]} failed ({result.returncode})")
    return result.stdout.rstrip("\n")


def git(*args, cwd=None):
    return run("git", "--no-optional-locks", "--no-replace-objects", *args, cwd=cwd)


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def repository():
    fetch = git("remote", "get-url", "--all", "origin")
    push = git("remote", "get-url", "--push", "--all", "origin")
    require(fetch == push, "origin 读写地址不一致")
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
                         r"([\w.-]+/[\w.-]+?)(?:\.git)?", fetch)
    require(match, "需要唯一的 GitHub origin 地址")
    return match.group(1)


def api(repo, endpoint):
    return json.loads(run("gh", "api", "--hostname", "github.com", f"repos/{repo}/{endpoint}"))


def worktrees():
    records = git("worktree", "list", "--porcelain", "-z")
    entries = []
    for block in records.strip("\0").split("\0\0"):
        entry = {}
        for field in block.split("\0"):
            key, _, value = field.partition(" ")
            entry[key] = value
        entries.append(entry)
    return entries


def check_tree(path, ref, sha):
    require(path.is_absolute() and path.is_dir() and path.resolve() == path,
            "路径缺失或经过链接，请人工核实")
    require(not Path.cwd().resolve().is_relative_to(path), "不得移除当前工作目录")
    require(Path(git("rev-parse", "--show-toplevel", cwd=path)).resolve() == path,
            "工作树身份变化")
    require(git("symbolic-ref", "HEAD", cwd=path) == ref and
            git("rev-parse", "HEAD", cwd=path) == sha, "工作树已切换分支或提交")
    admin = Path(git("rev-parse", "--absolute-git-dir", cwd=path)).resolve()
    common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
    require(admin.parent == common / "worktrees", "工作树不属于本仓库")
    require(not any((admin / marker).exists() for marker in (
        "rebase-apply", "rebase-merge", "sequencer", "MERGE_HEAD", "CHERRY_PICK_HEAD",
        "REVERT_HEAD", "BISECT_START", "index.lock", "locked", "modules"
    )), "工作树有进行中操作、锁或子模块数据")
    require(not git("-c", "core.fsmonitor=false", "status", "--porcelain", "--ignored",
                    "--untracked-files=all", "--ignore-submodules=none", cwd=path),
            "工作树包含改动、未跟踪或忽略文件")
    require(not any(line[:1] != "H" for line in git("ls-files", "-v", cwd=path).splitlines()),
            "索引中存在跳过检查的文件")


@dataclass(frozen=True)
class Plan:
    repo: str
    branch: str
    head: str
    merged: str
    remote: bool
    local: bool
    tree: Optional[Path]


def inspect(number):
    repo = repository()
    pr = api(repo, f"pulls/{number}")
    require(pr["merged"] and pr["merge_commit_sha"], "PR 尚未合并")
    base, head = pr["base"], pr["head"]
    branch, sha = head["ref"], head["sha"]
    require(head["repo"] and head["repo"]["id"] == base["repo"]["id"], "跳过外部仓库 PR")
    require(base["repo"]["full_name"].lower() == repo.lower(), "仓库标识已变化")
    require(base["ref"] == base["repo"]["default_branch"] and branch != base["ref"],
            "仅处理合入当前默认分支的任务")
    require(branch.startswith(("codex/", "feat/", "feature/", "fix/", "copilot/")),
            "非任务分支")
    ref = "refs/heads/" + branch
    git("check-ref-format", ref)
    upstream = dict(line.split("\t")[::-1] for line in
                    git("ls-remote", "--refs", "origin", "refs/heads/*").splitlines())
    main = upstream["refs/heads/" + base["ref"]]
    require(upstream.get(ref, sha) == sha, "远端分支已变化")
    if ref in upstream:
        info = api(repo, "branches/" + quote(branch, safe=""))
        require(not info["protected"] and info["commit"]["sha"] == sha,
                "远端分支受保护或提交已变化")
    try:
        git("merge-base", "--is-ancestor", pr["merge_commit_sha"], main)
    except RuntimeError as exc:
        raise RuntimeError("无法证实合并提交位于默认分支，请同步主线再核实") from exc
    for field in ("head", "base"):
        value = repo.split("/")[0] + ":" + branch if field == "head" else branch
        require(not api(repo, f"pulls?state=open&{field}={quote(value, safe='')}&per_page=1"),
                "另有开放 PR 使用此分支")
    local = git("for-each-ref", "--format=%(objectname)%(symref)", ref)
    require(not local or local == sha, "本地分支有其他提交")
    if local:
        tracking = git("for-each-ref", "--format=%(upstream)", ref)
        require(tracking in ("", "refs/remotes/origin/" + branch), "本地跟踪其他分支")
    entries = worktrees()
    root = Path(entries[0]["worktree"]).resolve()
    require(Path.cwd().resolve() == root, f"请从主检出根目录执行 {root}")
    matches = [entry for entry in entries if entry.get("branch") == ref]
    require(len(matches) <= 1, "多处检出此分支")
    tree = None
    if matches:
        entry = matches[0]
        tree = Path(entry["worktree"])
        task_path = (tree.parent.parent.parent.name == "_tasks"
                     and tree.parent.name.startswith("issue-"))
        managed = tree.parent.parent.name == "worktrees" and tree.parent.parent.parent.name == ".codex"
        require((task_path or managed) and tree.name == repo.split("/")[1],
                "仅处理与仓库同名的任务工作树")
        require(local and tree.resolve() != root and "locked" not in entry
                and "prunable" not in entry, "主目录、锁定或失效的工作树")
        require(not any(Path(row["worktree"]).resolve().is_relative_to(tree.resolve())
                        for row in entries if row != entry), "存在嵌套工作树")
        check_tree(tree, ref, sha)
    return Plan(repo, branch, sha, pr["merge_commit_sha"], ref in upstream, bool(local), tree)


def apply(number, plan):
    require(inspect(number) == plan, "预览后状态已变化，请重新核对")
    ref = "refs/heads/" + plan.branch
    if plan.remote:
        git("push", "--no-follow-tags", "--recurse-submodules=no",
            f"--force-with-lease={ref}:{plan.head}", "origin", ":" + ref)
        print("已清理远端任务分支")
    if plan.tree:
        check_tree(plan.tree, ref, plan.head)
        git("worktree", "remove", str(plan.tree))
        require(not plan.tree.exists(), "工作树目录仍有残留，请人工检查")
        print("已移除任务工作树", plan.tree)
    if plan.local:
        require(not any(row.get("branch") == ref for row in worktrees()), "本地分支仍被检出")
        git("update-ref", "--no-deref", "-d", ref, plan.head)
        print("已清理本地任务分支")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pr", required=True, type=int)
    parser.add_argument("--apply", action="store_true", help="执行已核实任务的清理")
    args = parser.parse_args()
    try:
        require(args.pr > 0, "PR 编号必须为正数")
        require(not any(os.environ.get(key) for key in (
            "GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"
        )), "请在常规 Git 环境中执行")
        plan = inspect(args.pr)
        print(f"PR #{args.pr} {plan.repo} {plan.branch} {plan.head} 合并提交 {plan.merged}")
        if not plan.local and not plan.remote:
            print("任务分支已清理")
            return 0
        print(f"待清理 远端={plan.remote} 本地={plan.local} 工作树={plan.tree or '无'}")
        if args.apply:
            apply(args.pr, plan)
        else:
            print("仅预览。核实证据已归档且无需继续使用后加 --apply。")
        return 0
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        print(f"停止清理，请复核当前状态。{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

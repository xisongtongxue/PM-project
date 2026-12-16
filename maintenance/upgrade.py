"""Central AiSoft L3 upgrades. Read-only preview unless --apply is specified."""
import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

SOURCE = "ahairsoft/aisoft-l3"
META = ".template-source.json"
SKILL = ".agents/skills/aisoft-l3-workpack/"
CI = ".github/workflows/quality.yml"
DOCS = {"AGENTS.md", "CONTRIBUTING.md", "docs/DEVELOPMENT.md", "docs/HANDOFF.md",
        "docs/adr/TEMPLATE.md", "docs/l3/README.md", ".github/pull_request_template.md",
        ".github/ISSUE_TEMPLATE/task.yml", ".gitmessage", SKILL + "SKILL.md"}
SENSITIVE = re.compile(
    r"permissions\s*:|pull_request_target|id.token|secrets[.\[]|github_token|"
    r"actions/checkout|runs-on:|uses:|workflow_run|persist-credentials|"
    r"branch.protection|admin:|contents:\s*write|sudo\b|--admin\b|"
    r"权限|凭据|提权|密钥|令牌|免审|跳过审批|绕过审批|生产部署", re.I)


class Stop(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Stop(reason)


def cmd(path, *args, data=None, env=None):
    result = subprocess.run(args, cwd=path, input=data, capture_output=True, env=env, timeout=120)
    require(not result.returncode, f"{args[0]} {args[1]} failed ({result.returncode}) "
            + result.stderr.decode(errors="replace").strip()[-230:])
    return result.stdout.decode("utf-8")


def git(path, *args, **kw):
    return cmd(path, "git", "-c", "submodule.recurse=false", *args, **kw).strip()


def api(route, method="GET", **payload):
    args = ["gh", "api", "--hostname", "github.com", "-X", method, route]
    if payload:
        args += ["--input", "-"]
    return json.loads(cmd(None, *args, data=json.dumps(payload).encode() if payload else None))


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, value):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf8", delete=False) as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
    os.replace(f.name, path)


def validate(config):
    require(config["schema"] == 1 and config["source_repository"] == SOURCE
            and config["source_branch"] == "main" and type(config["policy_revision"]) is int
            and isinstance(config["rule_paths"], list) and config["rule_paths"], "unknown template")
    return config["policy_revision"]


def classify(name, old, new):
    require(new is not None, "deletion requires review: " + name)
    diff = list(difflib.unified_diff((old or "").splitlines(), new.splitlines(), n=0))[2:]
    lines = [line[1:] for line in diff if line.startswith(("+", "-"))]
    require(not any(SENSITIVE.search(line.replace("分支和合并权限仍按项目约定。", ""))
                    for line in lines), "permission-sensitive: " + name)
    if name in DOCS or re.fullmatch(re.escape(SKILL) + r"references/[\w-]+\.md", name):
        return "rules"
    if name == CI:
        # Only allow additive test steps, never replace or remove existing steps.
        require(old and not any(line.startswith("-") for line in diff) and lines
                and len(lines) % 2 == 0 and all(
                    re.fullmatch(r"      - name: Test [\w -]+", label)
                    and re.fullmatch(r"        run: python3 -B -m unittest discover -s tests -p test_[a-z0-9_]+\.py", run)
                    for label, run in zip(lines[::2], lines[1:])), "CI change needs manual review")
        return "tools"
    if (name == SKILL + "agents/openai.yaml" or name in {"tooling/check_repo.py", "tooling/check_template_updates.py"}
            or re.fullmatch(r"(?:tests/test_|" + re.escape(SKILL) + r"scripts/)[a-z0-9_]+\.py", name)):
        return "tools"
    raise Stop("outside allowed rules: " + name)


def combine(name, old, new, local):
    if local == new or local == old:
        return new
    # For customized files only replay unambiguous insertions after an unchanged line.
    require(local is not None and old and name in {CI, "AGENTS.md"}, "conflict: " + name)
    a, b = old.splitlines(True), new.splitlines(True)
    for op, i, _, j, k in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        require(op == "insert" and i, "overlap: " + name)
        match = next((idx for idx in range(i-1, -1, -1) if a[idx].strip()), None)
        require(match is not None, "no anchor: " + name)
        anchor, extra = "".join(a[match:i]), "".join(b[j:k])
        require(local.count(anchor) == 1 and extra.strip() not in local, "ambiguous: " + name)
        local = local.replace(anchor, anchor + extra)
    return local


def tree(repo, rev):
    entries = {}
    for row in git(repo, "ls-tree", "-r", "-z", rev).split("\0"):
        if row:
            head, path = row.split("\t", 1)
            mode, _, oid = head.split()
            entries[path] = (mode, oid)
    return entries


def blob(repo, entries, path):
    if path not in entries:
        return None
    mode, oid = entries[path]
    require(mode == "100644", "unexpected mode: " + path)
    return cmd(repo, "git", "cat-file", "blob", oid)


def delta(source, start, end):
    old, new = tree(source, start), tree(source, end)
    a, b = (json.loads(blob(source, t, META)) for t in (old, new))
    require(validate(a) < validate(b), "source must advance")
    require({k: v for k, v in a.items() if k not in ("policy_revision", "rule_paths")} ==
            {k: v for k, v in b.items() if k not in ("policy_revision", "rule_paths")},
            "source metadata policy changed")
    require(set(a["rule_paths"]) <= set(b["rule_paths"]), "rule removal")
    changes = {}
    risk = "rules"
    for name in sorted(set(old) | set(new)):
        if old.get(name) == new.get(name) and name not in set(b["rule_paths"]) - set(a["rule_paths"]):
            continue
        if name in (META, "README.md") or name.startswith("maintenance/"):
            continue
        require(name in b["rule_paths"], "non-rule source change: " + name)
        before, after = blob(source, old, name), blob(source, new, name)
        require(name in a["rule_paths"] or before is None, "untracked baseline: " + name)
        if classify(name, before, after) == "tools":
            risk = "tools"
        changes[name] = (before, after)
    return a, b, changes, risk


def prepare(repo, rev, spec):
    a, b, changes, risk = spec
    current = tree(repo, rev) if rev else None

    def content(name):
        if current is not None:
            return blob(repo, current, name)
        p = repo / name
        require(p.resolve().is_relative_to(repo.resolve()) and not p.is_symlink(), "linked path: " + name)
        return p.read_text(encoding="utf8") if p.exists() else None

    config = json.loads(content(META))
    require(config == a, "project manifest differs from source baseline")
    files = {p: combine(p, before, after, content(p)) for p, (before, after) in changes.items()}
    files[META] = json.dumps(b, indent=2) + "\n"
    for p in set(b["rule_paths"]) - set(files):
        if current is not None:
            require(current.get(p, ("",))[0] == "100644", "missing: " + p)
        else:
            require(content(p) is not None, "missing: " + p)
    return files, risk


def local_apply(repo, files, backup):
    """Local-only project. Never publish, stage, switch branches or change product files."""
    before = {name: (repo / name).read_bytes() if (repo / name).exists() else None for name in files}
    backup.mkdir(parents=True, exist_ok=False)
    for name, data in before.items():
        if data is not None:
            p = backup / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
    save(backup / "new-files.json", [n for n, data in before.items() if data is None])
    for name, text in files.items():  # manifest is always written last
        p = repo / name
        require((p.read_bytes() if p.exists() else None) == before[name], "local file moved: "+name)
        p.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("wb", dir=p.parent, delete=False) as f:
            f.write(text.encode())
        os.replace(f.name, p)


def build(repo, base, files, links):
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        git(repo, "read-tree", base, env=env)
        for p, value in files.items():
            oid = git(repo, "hash-object", "-w", "--stdin", data=value.encode())
            git(repo, "update-index", "--add", "--cacheinfo", "100644," + oid + "," + p, env=env)
        for p, oid in links.items():
            git(repo, "update-index", "--cacheinfo", "160000," + oid + "," + p, env=env)
        oid = git(repo, "write-tree", env=env)
        git(repo, "diff", "--check", base, oid)
        paths = set(git(repo, "diff", "--name-only", base, oid).splitlines())
        require(paths <= set(files) | set(links) and META in paths, "unexpected indexed changes")
        return oid, len(paths)

def remote(repo, name):
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", name), "invalid repository")
    require(Path(git(repo, "rev-parse", "--show-toplevel")).resolve() == repo.resolve(), "wrong root")
    for args in [[], ["--push"]]:
        url = git(repo, "remote", "get-url", *args, "--all", "origin")
        require(url in ("https://github.com/" + name + ".git", "https://github.com/" + name,
                        "git@github.com:" + name + ".git"), "unexpected origin: " + name)


def separate(registry, path):
    """Reject controller state in a source or target checkout."""
    directory = path.resolve().parent
    roots = [registry["source"]] + [x["path"] for x in registry["projects"].values()]
    require(not any(directory.is_relative_to(Path(root).resolve()) for root in roots),
            "registry and backups must stay outside all repositories")
    require(SOURCE.lower() not in {n.lower() for n in registry["projects"]},
            "the public template cannot be an upgrade target")
    require(not any((p / ".git").exists() for p in [directory, *directory.parents]),
            "private registry cannot be kept in Git")


def ready(checks):
    require(checks and any(c.get("name") == "repository" for c in checks), "missing repository CI")
    require(all(c.get("conclusion") == "SUCCESS" or c.get("state") == "SUCCESS" for c in checks),
            "pending or failing checks")


def green(name, sha, wait=0):
    deadline = time.monotonic() + wait
    while True:
        data = api(f"repos/{name}/commits/{sha}/check-runs?per_page=100")
        checks = data["check_runs"]
        if checks and all(c["status"] == "completed" for c in checks):
            require(len(checks) == data["total_count"] and all(c["conclusion"] == "success" for c in checks)
                    and any(c["name"] == "repository" and c["app"]["slug"] == "github-actions"
                            for c in checks), "main CI failed or incomplete")
            return
        require(time.monotonic() < deadline, "main CI pending")
        time.sleep(6)


def pin(repo, base, path, child, record):
    require(record.get("verified") and record.get("merged"), "child not verified")
    require(tree(repo, base).get(path) == ("160000", record["base"]),
            "child includes unrelated history: " + path)
    url = git(repo, "config", "--blob", base + ":.gitmodules", "--get", "submodule." + path + ".url")
    require(url == "https://github.com/" + child + ".git", "submodule origin mismatch")
    return record["merged"]


def verify_pr(pr, state):
    require(pr["state"] == "OPEN" and pr["baseRefName"] == "main"
            and pr["baseRefOid"] == state["base"] and pr["headRefOid"] == state["head"]
            and pr["headRefName"] == state["branch"] and not pr["isCrossRepository"]
            and pr["changedFiles"] == state["count"] and not pr["isDraft"], "PR drift")
    require(pr["reviewDecision"] in (None, "", "APPROVED"), "review required")
    ready(pr["statusCheckRollup"])
    require(pr["mergeStateStatus"] == "CLEAN", "merge not clean")


def publish(repo, name, state, path, title, detail, wait):
    route = "repos/" + name
    def record(**updates):
        state.update(updates)
        save(path, state)

    if "issue" not in state:
        found = api(route + "/pulls?state=open&per_page=100")
        require(len(found) < 100 and not any("aisoft-l3" in p["head"]["ref"].lower()
                or "l3-" in p["head"]["ref"].lower() for p in found), "existing upgrade PR")
        issue = api(route + "/issues", "POST", title=title, body=detail)
        record(issue=issue["number"], branch=f"codex/{issue['number']}-l3-auto-v{state['version']}")
    if "head" not in state:
        record(head=git(repo, "commit-tree", state["tree"], "-p", state["base"], "-m", title,
                        "-m", detail + "\n\nRefs #" + str(state["issue"])))
    if "url" not in state:
        git(repo, "push", "--no-recurse-submodules", "origin", state["head"] + ":refs/heads/" + state["branch"])
        found = api(route + "/pulls?state=all&head=" + name.split("/")[0] + ":" + state["branch"])
        require(len(found) <= 1, "ambiguous PR")
        pr = found[0] if found else api(route + "/pulls", "POST", title=title,
             body=f"Closes #{state['issue']}\n\n" + detail, head=state["branch"], base="main")
        record(url=pr["html_url"], number=pr["number"])
    print(name, state["url"], flush=True)
    deadline = time.monotonic() + wait
    fields = ("state,baseRefName,baseRefOid,headRefOid,headRefName,isCrossRepository,changedFiles,"
              "isDraft,reviewDecision,statusCheckRollup,mergeStateStatus")
    while True:
        pr = json.loads(cmd(repo, "gh", "pr", "view", state["url"], "--json", fields))
        if pr["state"] != "OPEN" or (pr["statusCheckRollup"] and
                all(c.get("status") in (None, "COMPLETED") for c in pr["statusCheckRollup"])
                and pr["mergeStateStatus"] != "UNKNOWN"):
            break
        require(time.monotonic() < deadline, "PR checks pending")
        time.sleep(6)
    verify_pr(pr, state)
    require(api(route + "/git/ref/heads/main")["object"]["sha"] == state["base"], "base advanced")
    result = api(route + "/pulls/" + str(state["number"]) + "/merge", "PUT",
                 sha=state["head"], merge_method="merge")
    require(result.get("merged"), "merge rejected")
    record(merged=result["sha"])


def verify_merge(repo, name, state, path, wait):
    pr = api(f"repos/{name}/pulls/{state['number']}")
    require(pr["merged"] and pr["head"]["sha"] == state["head"], "unverified merge")
    sha = pr["merge_commit_sha"]
    obj = api(f"repos/{name}/git/commits/{sha}")
    require(obj["tree"]["sha"] == state["tree"] and
            [p["sha"] for p in obj["parents"]] == [state["base"], state["head"]], "unexpected merge")
    green(name, sha, wait)
    state.update(verified=True, merged=sha)
    save(path, state)
    print(name, "verified", sha, flush=True)


def release(repo):
    remote(repo, SOURCE)
    tip = api("repos/" + SOURCE + "/git/ref/heads/main")["object"]["sha"]
    require(git(repo, "rev-parse", "origin/main") == tip, "fetch trusted source first")
    history = {}
    for oid in git(repo, "rev-list", "--first-parent", tip, "--", META).splitlines():
        rev = validate(json.loads(git(repo, "show", oid + ":" + META)))
        require(rev not in history, "ambiguous source history")
        history[rev] = oid
    latest = next(iter(history))
    require(latest == max(history), "source rollback")
    changed = git(repo, "diff", "--name-only", history[latest], tip).splitlines()
    require(all(p.startswith("maintenance/") or p in ("README.md", ".github/workflows/maintenance.yml")
                for p in changed), "unversioned source changes")
    green(SOURCE, history[latest])
    return latest, history


def process(args, registry, name, latest, history, directory):
    spec = registry["projects"][name]
    repo = Path(spec["path"]).resolve()
    source = Path(registry["source"]).resolve()
    local = name.startswith("local:")
    path = directory / (hashlib.sha256(name.encode()).hexdigest() + ".json")
    state = read(path) if path.exists() else {}
    if local:
        require(Path(git(repo, "rev-parse", "--show-toplevel")).resolve() == repo and
                not git(repo, "remote"), "offline target changed")
        base = None
        config = read(repo / META)
    else:
        remote(repo, name)
        info = api("repos/" + name)
        require(info["full_name"] == name and info["id"] == spec["id"] and not info["archived"]
                and info["default_branch"] == "main" and info["delete_branch_on_merge"], "repository policy changed")
        base = api("repos/" + name + "/git/ref/heads/main")["object"]["sha"]
        if state.get("number") and not state.get("verified") and base != state["base"]:
            if args.apply:
                verify_merge(repo, name, state, path, args.wait)
            else:
                print(name, "verify prior PR", state["url"])
            return
        if state.get("verified") and state.get("merged") == base:
            print(name, "current", latest, flush=True)
            return
        require(git(repo, "rev-parse", "origin/main") == base, "fetch current origin/main before upgrading")
        config = json.loads(git(repo, "show", base + ":" + META))
    version = validate(config)
    if version == latest:
        require(config == json.loads(git(source, "show", history[latest] + ":" + META)), "manifest drift")
        print(name, "current", version, flush=True)
        return
    require(version in history and version < latest, "unrecognized target revision")
    require(not state or (state.get("base") == base and state["source"] == history[latest]
                          and not state.get("verified")), "base or release changed")
    files, risk = prepare(repo, base, delta(source, history[version], history[latest]))
    links = {}
    for p, child in spec.get("links", {}).items():
        require(child in registry["projects"] and not local, "unregistered dependency")
        journal = directory / (hashlib.sha256(child.encode()).hexdigest() + ".json")
        if not journal.exists() and not args.apply:
            require(tree(repo, base).get(p, ("",))[0] == "160000", "not a submodule")
            continue
        child_state = read(journal)
        require(child_state["source"] == history[latest], "wrong child release")
        links[p] = pin(repo, base, p, child, child_state)
    print(name, version, "->", latest, risk, sorted(files), "dependencies", list(spec.get("links", {})), flush=True)
    if not args.apply:
        return
    pilot = registry["pilot"]
    if name != pilot:
        pilot_file = directory / (hashlib.sha256(pilot.encode()).hexdigest() + ".json")
        checkpoint = read(pilot_file)
        require(checkpoint.get("verified") and checkpoint.get("source") == history[latest], "pilot not green")
    if risk == "tools":
        require(args.assessed == history[latest], "need exact commit after tests and impact review")
    if local:
        require(not git(repo, "diff", "--name-only", "--", *files) and
                not git(repo, "diff", "--cached", "--name-only", "--", *files), "local edits")
        local_apply(repo, files, path.with_suffix(".backup"))
        save(path, dict(source=history[latest], version=latest, local=True))
        return
    oid, count = build(repo, base, files, links)
    if not state:
        state = dict(base=base, source=history[latest], tree=oid, version=latest, count=count)
    require(state["tree"] == oid and state["count"] == count, "planned changes drifted")
    title = f"同步 AiSoft L3 第 {latest} 版协作规则"
    detail = (f"从第 {version} 版升级至 {SOURCE}@{history[latest]}。保留已有项目约定。\n\n"
              f"A01 核实规则清单、基线与差异范围，分类为 {risk}。\n\n"
              "A02 仅更新协作文件和已验证的子模块引用，git diff --check 通过。检查结果见 CI。\n\n"
              "A03 合并后核对主线检查。未构建或发布产品，未单独进行人工评审。需要回退时通过 PR 还原本次提交。")
    for p, sha in links.items():
        detail += "\n\n" + p + " → " + sha
    publish(repo, name, state, path, title, detail, args.wait)
    verify_merge(repo, name, state, path, args.wait)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("registry", type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--assessed", help="exact tested and impact-reviewed source release SHA")
    parser.add_argument("--wait", type=int, default=180)
    parser.add_argument("--only", nargs="+")
    args = parser.parse_args()
    registry = read(args.registry)
    separate(registry, args.registry)
    latest, history = release(Path(registry["source"]))
    print("release", latest, history[latest], flush=True)
    directory = args.registry.resolve().parent / ("v" + str(latest))
    if args.apply:
        directory.mkdir(exist_ok=True)
    targets = registry["projects"]
    require(registry["pilot"] in targets, "unknown pilot")
    requested = args.only or list(targets)
    require(set(requested) <= set(targets), "unknown project")
    failed = False
    for name in sorted(requested, key=lambda n: (n != registry["pilot"], bool(targets[n].get("links")))):
        lock = directory / (hashlib.sha256(name.encode()).hexdigest() + ".lock")
        try:
            if args.apply:
                lock.touch(exist_ok=False)
            try:
                process(args, registry, name, latest, history, directory)
            finally:
                if args.apply:
                    lock.unlink()
        except (Stop, ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as exc:
            failed = True
            print("STOP", name, str(exc), file=sys.stderr, flush=True)
            if name == registry["pilot"] and args.apply:
                break
    return int(failed)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (Stop, ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
        sys.exit("STOP " + str(error))

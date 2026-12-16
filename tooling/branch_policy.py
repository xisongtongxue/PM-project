"""Check or enable automatic PR head deletion for this template project."""
import argparse
import json
from pathlib import Path
import sys

from .finish_task import git, repository, require, run


SOURCE = "ahairsoft/aisoft-l3"
QUERY = """
query($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    nameWithOwner viewerPermission isArchived deleteBranchOnMerge
  }
}
"""


def read_setting(repo):
    owner, name = repo.split("/")
    response = run("gh", "api", "--hostname", "github.com", "graphql",
                   "-f", "query=" + QUERY, "-f", "owner=" + owner, "-f", "name=" + name)
    info = json.loads(response)["data"]["repository"]
    require(info["nameWithOwner"].lower() == repo.lower(), "origin 仓库名称已变化")
    return info


def check(repo, apply):
    info = read_setting(repo)
    if info["deleteBranchOnMerge"] is True:
        return True
    if not apply:
        return False
    require(info["viewerPermission"] == "ADMIN" and not info["isArchived"],
            "需要未归档仓库的管理员权限")
    require(repository() == repo, "origin 已变化")
    run("gh", "api", "--hostname", "github.com", "--method", "PATCH",
        "repos/" + repo, "-F", "delete_branch_on_merge=true", "--silent")
    return read_setting(repo)["deleteBranchOnMerge"] is True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="开启合并后自动删除源分支")
    args = parser.parse_args()
    try:
        root = Path(git("rev-parse", "--show-toplevel")).resolve()
        require(Path.cwd().resolve() == root, "请从项目仓库根目录执行")
        config = json.loads((root / ".template-source.json").read_text(encoding="utf-8-sig"))
        require(config.get("source_repository", "").lower() == SOURCE, "模板来源不匹配")
        repo = repository()
        enabled = check(repo, args.apply)
        print(repo, "合并后自动删除源分支已开启" if enabled else "未确认开启，请复查仓库设置")
        return 0 if enabled else 1
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"无法核实自动删除源分支设置。{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

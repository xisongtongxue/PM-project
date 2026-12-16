"""Read-only project triage. Run from a trusted Skill, never execute target code."""
import argparse
import json
from pathlib import Path, PureWindowsPath

SOURCE = "ahairsoft/aisoft-l3"
LEGACY = "mCapricorn/dev-collaboration-template"


def detect(root, latest=None):
    """Recommend a route, without granting permission or assuming tests passed."""
    root = Path(root).resolve(strict=True)
    manifest = root / ".template-source.json"
    guide = root / "docs/l3/README.md"
    if not manifest.exists() and not manifest.is_symlink():
        if guide.is_file() and (guide.parent / "CI-SETUP.md").is_file():
            return {"action": "standalone"}
        if guide.parent.exists() or (root / ".agents/skills/aisoft-l3-workpack").exists():
            return {"action": "inspect", "reason": "partial"}
        existing = any(p.name != ".git" for p in root.iterdir())
        return {"action": "onboard" if existing else "initialize"}

    def safe(path):
        return (isinstance(path, str) and path and not PureWindowsPath(path).anchor
                and ".." not in PureWindowsPath(path).parts and ":" not in path
                and (root / path).resolve().is_relative_to(root))

    try:
        if manifest.is_symlink():
            return {"action": "inspect", "reason": "linked manifest"}
        data = json.loads(manifest.read_text(encoding="utf-8-sig"))
        source, revision = data["source_repository"], data["policy_revision"]
        if source == LEGACY:
            return {"action": "migrate", "source": source}
        rules = data["rule_paths"]
        if (source != SOURCE or data["schema"] != 1 or data["source_branch"] != "main"
                or type(revision) is not int or revision < 1 or not isinstance(rules, list)
                or not rules or not all(safe(p) for p in rules)):
            return {"action": "inspect", "reason": "unrecognized manifest"}
        required = set(rules) | {"AGENTS.md", "docs/l3/README.md"}
        missing = sorted(p for p in required if not safe(p) or not (root / p).is_file())
        status = root / "docs/status.md"
        fresh = (safe("docs/status.md") and status.is_file()
                 and "待项目初始化" in status.read_text(encoding="utf-8-sig"))
    except (ValueError, TypeError, KeyError, OSError, RuntimeError):
        return {"action": "inspect", "reason": "unreadable project metadata"}
    if latest is not None and revision > latest:
        action = "inspect"
    elif latest is not None and revision < latest:
        action = "upgrade"
    elif missing:
        action = "repair"
    elif fresh:
        action = "configure"
    elif latest is None:
        action = "unverified"
    else:
        action = "continue"
    return dict(action=action, revision=revision, latest=latest, missing=missing,
                needs_configuration=fresh)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--latest", type=int, help="verified upstream policy_revision")
    args = parser.parse_args()
    print(json.dumps(detect(args.project, args.latest), ensure_ascii=False))

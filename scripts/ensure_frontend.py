"""前端产物一致性校验与自动增量重编工具。

解决 git pull / 热更新部署后因 frontend/dist/index.html 已存在而跳过重编导致沿用旧前端的问题：
1. 对 frontend 源码树（package*.json、index.html、tsconfig.json、vite.config.ts、src/**、public/**）计算确定性 SHA-256；
2. 对比 frontend/node_modules/.deps-stamp，依赖变更或缺失时自动执行 npm install；
3. 对比 frontend/dist/.build-stamp.json，源码哈希不一致或产物缺失时自动重跑 npm run build 并刷新指纹。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

TRACKED_ROOT_FILES = (
    "package.json",
    "package-lock.json",
    "index.html",
    "tsconfig.json",
    "vite.config.ts",
)
TRACKED_DIRS = ("src", "public")
DEPS_STAMP_REL = Path("node_modules") / ".deps-stamp"
BUILD_STAMP_REL = Path("dist") / ".build-stamp.json"


def _find_npm() -> str | None:
    if sys.platform == "win32":
        for name in ("npm.cmd", "npm.exe", "npm"):
            found = shutil.which(name)
            if found:
                return found
        return None
    return shutil.which("npm")


def compute_deps_hash(fe_dir: Path) -> str:
    digest = hashlib.sha256()
    for rel in ("package.json", "package-lock.json"):
        p = fe_dir / rel
        if p.is_file():
            digest.update(rel.encode("utf-8") + b"\0")
            digest.update(p.read_bytes() + b"\0")
    return digest.hexdigest()


def compute_frontend_source_hash(fe_dir: Path) -> str:
    digest = hashlib.sha256()
    files: list[Path] = []
    for name in TRACKED_ROOT_FILES:
        candidate = fe_dir / name
        if candidate.is_file():
            files.append(candidate)
    for sub in TRACKED_DIRS:
        sub_dir = fe_dir / sub
        if sub_dir.is_dir():
            for child in sub_dir.rglob("*"):
                if child.is_file() and not child.name.startswith("."):
                    files.append(child)

    for file_path in sorted(files, key=lambda p: p.relative_to(fe_dir).as_posix()):
        rel_posix = file_path.relative_to(fe_dir).as_posix()
        raw = file_path.read_bytes()
        digest.update(rel_posix.encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(raw).digest())
    return digest.hexdigest()


def is_frontend_up_to_date(repo_root: Path) -> tuple[bool, str]:
    fe_dir = repo_root / "frontend"
    source_hash = compute_frontend_source_hash(fe_dir)
    dist_index = fe_dir / "dist" / "index.html"
    stamp_file = fe_dir / BUILD_STAMP_REL
    if not dist_index.is_file() or not stamp_file.is_file():
        return False, source_hash
    try:
        meta = json.loads(stamp_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, source_hash
    return meta.get("source_hash") == source_hash, source_hash


def ensure_frontend_built(repo_root: Path, *, force: bool = False, quiet_if_fresh: bool = True) -> bool:
    """确保 frontend/dist 与当前前端源码完全一致。返回是否实际触发了构建。"""
    fe_dir = repo_root / "frontend"
    if not (fe_dir / "package.json").is_file():
        return False

    up_to_date, source_hash = is_frontend_up_to_date(repo_root)
    if up_to_date and not force:
        if not quiet_if_fresh:
            print(f"前端产物已是最新 ({source_hash[:12]})，无需重新构建。", flush=True)
        return False

    npm_bin = _find_npm()
    if not npm_bin:
        dist_index = fe_dir / "dist" / "index.html"
        if dist_index.is_file():
            print("警告：前端源码已变更，但当前环境未安装 npm，无法自动重编 frontend/dist。", file=sys.stderr)
            return False
        raise RuntimeError("未检测到 npm 且 frontend/dist 不存在，无法构建 Vue 3 控制台。")

    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from app.core.local_access import child_environment

    env = {**child_environment(), "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD": "1"}
    deps_hash = compute_deps_hash(fe_dir)
    deps_stamp = fe_dir / DEPS_STAMP_REL
    current_deps = deps_stamp.read_text(encoding="utf-8").strip() if deps_stamp.is_file() else ""
    if not (fe_dir / "node_modules").is_dir() or current_deps != deps_hash:
        print("正在同步前端 npm 依赖...", flush=True)
        subprocess.run(
            [npm_bin, "--prefix", str(fe_dir), "install", "--no-audit", "--no-fund"],
            check=True,
            env=env,
        )
        deps_stamp.parent.mkdir(parents=True, exist_ok=True)
        deps_stamp.write_text(deps_hash + "\n", encoding="utf-8")

    print(f"检测到前端源码更新 ({source_hash[:12]})，正在构建 Vue 3 生产产物...", flush=True)
    subprocess.run([npm_bin, "--prefix", str(fe_dir), "run", "build"], check=True, env=env)

    # 重新核算构建结束时的源码哈希并写入指纹文件
    final_hash = compute_frontend_source_hash(fe_dir)
    stamp_file = fe_dir / BUILD_STAMP_REL
    stamp_file.parent.mkdir(parents=True, exist_ok=True)
    stamp_file.write_text(
        json.dumps(
            {
                "source_hash": final_hash,
                "deps_hash": deps_hash,
                "built_at": int(time.time()),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"前端构建完成 ({final_hash[:12]})。", flush=True)
    return True


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    force_flag = "--force" in sys.argv[1:]
    ensure_frontend_built(root, force=force_flag, quiet_if_fresh=False)

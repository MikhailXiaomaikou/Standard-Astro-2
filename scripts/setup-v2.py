#!/usr/bin/env python3
"""Install this checkout's locked dependencies without importing another runtime.

Run with --check for a read-only, offline environment preflight. Installation
requires internet access; it never starts services or replaces saved secrets.
"""

from __future__ import annotations

import argparse
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
VENV = ROOT / "backend" / "venv"
PYTHON = VENV / "bin" / "python"
NEWTON_VENV = ROOT / "backend" / "newton-venv"
NEWTON_PYTHON = NEWTON_VENV / "bin" / "python"
CACHE = ROOT / ".local" / "setup"
NODE_VERSIONS = "Node.js 20.19+（20 系列）、22.12+（22 系列）或 24+"


class SetupError(RuntimeError):
    pass


def project_path(relative: str) -> Path:
    path = ROOT / relative
    # Directory links could point npm or an installer at the original project.
    current = path
    while current != ROOT:
        if current.is_symlink():
            raise SetupError(f"拒绝使用共享链接：{relative}")
        current = current.parent
    if not path.resolve().is_relative_to(ROOT):
        raise SetupError(f"路径不属于此项目：{relative}")
    if path.is_file() and path.stat().st_nlink > 1:
        raise SetupError(f"拒绝修改共享文件：{relative}")
    return path


def installer_environment() -> dict[str, str]:
    allowed = {"PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TERM",
               "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS"}
    env = {key: value for key, value in os.environ.items() if key in allowed}
    # Managed networks may require a proxy even for public downloads. Only
    # pass plain endpoints, never URL credentials, tokens or registry overrides.
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        value = os.environ.get(key, "")
        if re.fullmatch(r"https?://(?:[a-z0-9._-]+|\[[a-f0-9:.]+\])(?::[0-9]{1,5})?/?", value, re.I):
            env[key] = value
    for key in ("NO_PROXY", "no_proxy"):
        value = os.environ.get(key, "")
        if re.fullmatch(r"[a-zA-Z0-9._*:/,\[\] \t-]+", value):
            env[key] = value
    env.update({
        "PYTHONNOUSERSITE": "1", "UV_CACHE_DIR": str(CACHE / "uv-cache"),
        "UV_PYTHON_INSTALL_DIR": str(CACHE / "python"), "UV_LINK_MODE": "copy",
        "PIP_CONFIG_FILE": os.devnull,
        "NPM_CONFIG_USERCONFIG": os.devnull,
        # npm rejects using the same filename for both configuration levels.
        "NPM_CONFIG_GLOBALCONFIG": str(CACHE / "empty-global.npmrc"),
        "NPM_CONFIG_CACHE": str(CACHE / "npm-cache"),
    })
    return env


def check_mutable_tree(path: Path, *, interpreter_links: bool = False) -> None:
    """A local prefix is insufficient if a package/cache subdirectory is shared."""
    if not path.exists():
        return
    hardlinks: dict[tuple[int, int], list[Path]] = {}
    for item in path.rglob("*"):
        info = item.lstat()
        if stat.S_ISLNK(info.st_mode):
            relative = item.relative_to(path).as_posix()
            if interpreter_links and relative in {"bin/python", "bin/python3", "bin/python3.11", "bin/python3.12"}:
                continue
            if not item.resolve().is_relative_to(path):
                raise SetupError(f"依赖或缓存目录含外部链接：{item.relative_to(ROOT)}")
        elif stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
            if path != ROOT / "frontend/node_modules":
                raise SetupError(f"依赖或缓存目录含共享文件：{item.relative_to(ROOT)}")
            # esbuild links its binary to the platform package during npm ci.
            # Every name for that inode must be inside this node_modules tree.
            hardlinks.setdefault((info.st_dev, info.st_ino), []).append(item)
    for names in hardlinks.values():
        if len(names) != names[0].lstat().st_nlink:
            raise SetupError(f"依赖目录含外部共享文件：{names[0].relative_to(ROOT)}")


def run(command: list[str], *, cwd: Path | None = None, capture: bool = False) -> str:
    result = subprocess.run(command, cwd=cwd or ROOT, env=installer_environment(),
                            check=True, text=True, capture_output=capture)
    return result.stdout.strip() if capture else ""


def python_info(executable: str) -> dict:
    return json.loads(run([executable, "-I", "-c",
                           "import json,sys;print(json.dumps({'version':list(sys.version_info[:2]),'prefix':sys.prefix,'base_prefix':sys.base_prefix}))"], capture=True))


def check_venv() -> bool:
    project_path("backend/venv")
    if not VENV.exists():
        return False
    if not PYTHON.is_file():
        raise SetupError("backend/venv 已存在但不是完整环境；请先另行备份该目录，再重新安装。")
    info = python_info(str(PYTHON))
    if info["version"] != [3, 11] or Path(info["prefix"]).resolve() != VENV.resolve() or info["prefix"] == info["base_prefix"]:
        raise SetupError("现有 backend/venv 不是此项目独立的 Python 3.11 环境；不会覆盖。")
    config = project_path("backend/venv/pyvenv.cfg").read_text()
    if not re.search(r"^include-system-site-packages\s*=\s*false\s*$", config, re.M | re.I):
        raise SetupError("backend/venv 启用了共享系统包；请使用独立环境。")
    check_mutable_tree(VENV, interpreter_links=True)
    return True


def check_newton_venv() -> bool:
    project_path("backend/newton-venv")
    if not NEWTON_VENV.exists():
        return False
    if not NEWTON_PYTHON.is_file():
        raise SetupError("backend/newton-venv 已存在但不是完整环境；请先备份该目录，不会覆盖。")
    info = python_info(str(NEWTON_PYTHON))
    if (info["version"] != [3, 12] or Path(info["prefix"]).resolve() != NEWTON_VENV.resolve()
            or info["prefix"] == info["base_prefix"]):
        raise SetupError("Newton–SFR 需要此项目独立的 Python 3.12 环境；不会覆盖现有环境。")
    config = project_path("backend/newton-venv/pyvenv.cfg").read_text()
    if not re.search(r"^include-system-site-packages\s*=\s*false\s*$", config, re.M | re.I):
        raise SetupError("Newton–SFR 环境启用了共享系统包；请使用独立环境。")
    check_mutable_tree(NEWTON_VENV, interpreter_links=True)
    return True


def newton_dependencies_ready() -> bool:
    """Import binary extensions as well as checking the pinned direct versions."""
    requirements = project_path("backend/requirements-newton-sfr.txt")
    expected = dict(line.strip().split("==", 1) for line in requirements.read_text().splitlines()
                    if line.strip() and not line.lstrip().startswith("#"))
    code = (
        "import importlib,importlib.metadata,json,torch; "
        "names=['numpy','pandas','torch','astropy','pyarrow']; "
        "[importlib.import_module(name) for name in names]; "
        "assert torch.tensor([1.],device='cpu').item()==1.; "
        "print(json.dumps({name:importlib.metadata.version(name).split('+')[0] for name in names}))"
    )
    try:
        actual = json.loads(run([str(NEWTON_PYTHON), "-I", "-B", "-c", code], capture=True))
    except (OSError, subprocess.CalledProcessError, ValueError):
        return False
    return actual == expected


def prepare_newton_environment(uv: str | None, base_python: str | None) -> None:
    """Install only into the dedicated CPU environment; preserve the core venv."""
    existing = check_newton_venv()
    if existing and newton_dependencies_ready():
        print("Newton–SFR 独立 CPU 环境及固定依赖已验证；直接复用。", flush=True)
        return
    project_path(".local/setup")
    check_mutable_tree(CACHE)
    CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not existing:
        if uv:
            run([uv, "--no-config", "venv", "--no-project", "--python", "3.12", str(NEWTON_VENV)])
        elif base_python:
            run([base_python, "-I", "-m", "venv", str(NEWTON_VENV)])
        else:
            raise SetupError("Newton–SFR 需要 uv 或独立的 Python 3.12；请安装后重新运行 Setup.command。")
        if not check_newton_venv():
            raise SetupError("Newton–SFR 独立环境未创建成功。")
    requirements = project_path("backend/requirements-newton-sfr.txt")
    print("正在为 Newton–SFR 安装独立 CPU 依赖…", flush=True)
    if uv:
        run([uv, "--no-config", "pip", "install", "--python", str(NEWTON_PYTHON),
             "--torch-backend", "cpu", "-r", str(requirements)])
    else:
        run([str(NEWTON_PYTHON), "-I", "-m", "ensurepip", "--upgrade"])
        run([str(NEWTON_PYTHON), "-I", "-c", "from pip._internal.configuration import Configuration; c=Configuration(isolated=True); c.load(); assert not dict(c.items()), 'pip configuration isolation failed'"])
        # Linux's default PyPI torch wheels include CUDA; request CPU explicitly.
        if sys.platform.startswith("linux"):
            torch_pin = next(line.strip() for line in requirements.read_text().splitlines()
                             if line.strip().startswith("torch=="))
            run([str(NEWTON_PYTHON), "-I", "-m", "pip", "--isolated", "install",
                 "--index-url", "https://download.pytorch.org/whl/cpu", torch_pin])
        run([str(NEWTON_PYTHON), "-I", "-m", "pip", "--isolated", "install",
             "--disable-pip-version-check", "--cache-dir", str(CACHE / "pip-cache"), "-r", str(requirements)])
    if not newton_dependencies_ready():
        raise SetupError("Newton–SFR 固定依赖或 CPU 导入检查失败；安装未完成，请检查上面的安装输出。")


def check_node() -> str:
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node or not npm:
        raise SetupError(f"需要 {NODE_VERSIONS} 和 npm。安装后请重新运行安装程序。")
    version = run([node, "--version"], capture=True).lstrip("v").split(".")
    major, minor = int(version[0]), int(version[1])
    if not ((major == 20 and minor >= 19) or (major == 22 and minor >= 12) or major >= 24):
        raise SetupError(f"当前 Node.js 不满足前端锁文件要求，请使用 {NODE_VERSIONS}。")
    return npm


def bootstrap_python(version: str = "3.11") -> str | None:
    wanted = [int(part) for part in version.split(".")]
    for executable in dict.fromkeys(filter(None, [shutil.which("python" + version), sys.executable])):
        try:
            info = python_info(executable)
        except (OSError, subprocess.CalledProcessError, ValueError):
            continue
        if info["version"] == wanted and info["prefix"] == info["base_prefix"]:
            return executable
    return None


def enable_tasks_unless_configured(path: Path) -> bool:
    """Append a local default once; an explicit false is a user's decision."""
    if path.is_symlink() or (path.exists() and path.stat().st_nlink > 1):
        raise SetupError("任务设置文件不能是共享链接。")
    content = path.read_text() if path.exists() else ""
    if re.search(r"^\s*RESEARCH_TASKS_ENABLED\s*=", content, re.M):
        return False
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags, 0o600), "a") as handle:
        if content and not content.endswith("\n"):
            handle.write("\n")
        handle.write("# Standard Astro 2.1 local task center\nRESEARCH_TASKS_ENABLED=true\n")
        handle.flush()
        os.fsync(handle.fileno())
    return True


def load_launcher():
    spec = importlib.util.spec_from_file_location("astro_v2_launcher", ROOT / "scripts" / "dev-v2.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="只检查当前环境；不安装、不联网、不写入设置")
    args = parser.parse_args()
    try:
        for relative in ("backend", "frontend", "backend/requirements.lock", "backend/requirements-newton-sfr.txt", "frontend/package-lock.json",
                         "frontend/node_modules", ".local/setup", ".local/runtime"):
            project_path(relative)
        empty_npm_config = project_path(".local/setup/empty-global.npmrc")
        if empty_npm_config.exists() and empty_npm_config.read_text().strip():
            raise SetupError(".local/setup/empty-global.npmrc 必须为空；不会读取或覆盖其中的自定义设置。")
        npm = check_node()
        existing = check_venv()
        newton_existing = check_newton_venv()
        check_mutable_tree(ROOT / "frontend/node_modules")
        check_mutable_tree(CACHE)
        npm_config = project_path("frontend/.npmrc")
        if npm_config.exists() and any(line.strip() and not line.lstrip().startswith(("#", ";")) for line in npm_config.read_text().splitlines()):
            raise SetupError("frontend/.npmrc 包含自定义安装配置；为防止复用旧账户或外部目录，隔离安装不会读取它。请先另行保管此文件。")
        uv = shutil.which("uv")
        base_python = None if existing or uv else bootstrap_python()
        if not existing and not uv and not base_python:
            raise SetupError("需要 uv 或独立的 Python 3.11。安装其中之一后再次运行 Setup.command。")
        newton_base = None if newton_existing or uv else bootstrap_python("3.12")
        if not newton_existing and not uv and not newton_base:
            raise SetupError("Newton–SFR 需要 uv 或独立的 Python 3.12。安装后再次运行 Setup.command。")
        launcher = load_launcher()
        launcher.local_settings()  # Reject invalid existing flags, without rewriting them.
        if args.check:
            if newton_existing and not newton_dependencies_ready():
                raise SetupError("Newton–SFR 环境缺少固定依赖或无法导入；运行 Setup.command 安装后再检查。")
            print("环境预检通过；没有安装软件或修改设置。")
            print("Python 3.11 环境：" + ("已存在" if existing else "将在安装时创建"))
            print("Newton–SFR Python 3.12 CPU 环境：" + ("固定依赖已验证" if newton_existing else "将在安装时创建并安装依赖"))
            print("前端依赖：" + ("已存在" if (ROOT / "frontend/node_modules").is_dir() else "将在安装时安装"))
            print("此预检不替代依赖锁文件安装和项目测试。")
            return 0
        launcher.initialize_paths()
        CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (launcher.RUNTIME / "launcher.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if any(launcher.owned_process(service, record) for service, record in launcher.read_state()["services"].items()):
                raise SetupError("请先运行 backend/venv/bin/python scripts/dev-v2.py stop 或双击 Stop.command，再安装依赖。")
            if not existing:
                print("正在创建此项目独立的 Python 3.11 环境…", flush=True)
                if uv:
                    run([uv, "--no-config", "venv", "--no-project", "--python", "3.11", str(VENV)])
                else:
                    run([base_python, "-I", "-m", "venv", str(VENV)])
                check_venv()
            print("正在安装后端哈希锁定依赖…", flush=True)
            if uv:
                run([uv, "--no-config", "pip", "sync", "--python", str(PYTHON), "--require-hashes", str(ROOT / "backend/requirements.lock")])
                # Scientific manifest export invokes this interpreter's pip
                # freeze. uv sync can remove pip because it is not a runtime
                # dependency in requirements.lock; seed it from Python itself.
                run([str(PYTHON), "-I", "-m", "ensurepip", "--upgrade"])
            else:
                run([str(PYTHON), "-I", "-m", "ensurepip", "--upgrade"])
                # Confirm the installed pip honors /dev/null even with --isolated,
                # rather than silently loading global or this venv's pip.conf.
                run([str(PYTHON), "-I", "-c", "from pip._internal.configuration import Configuration; c=Configuration(isolated=True); c.load(); assert not dict(c.items()), 'pip configuration isolation failed'"])
                run([str(PYTHON), "-I", "-m", "pip", "--isolated", "install", "--require-hashes",
                     "--disable-pip-version-check", "--cache-dir", str(CACHE / "pip-cache"),
                     "-r", str(ROOT / "backend/requirements.lock")])
            run([str(PYTHON), "-I", "-m", "pip", "--isolated", "--version"], capture=True)
            prepare_newton_environment(uv, newton_base)
            print("正在按 package-lock.json 安装前端依赖…", flush=True)
            run([npm, "ci", "--no-audit", "--no-fund"], cwd=ROOT / "frontend")
            launcher.local_settings()
            enabled = enable_tasks_unless_configured(launcher.RUNTIME / "settings.env")
        print("安装完成。运行 backend/venv/bin/python scripts/dev-v2.py start 或双击 Start.command 启动 Standard Astro。")
        print("已为本地启用研究任务。" if enabled else "已有任务开关已保留，包括显式关闭的设置。")
        print("已有账户、数据、密钥和其他功能开关均未替换；没有连接旧项目环境。")
        return 0
    except (SetupError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"安装未完成：{exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(f"隔离检查未通过：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

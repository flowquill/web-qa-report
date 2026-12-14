"""Portable, per-user dependencies. Never change a system Python or a global npm prefix."""

import os
import shutil
import subprocess
import sys
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WIN = os.name == "nt"
CACHE = (
    Path(os.getenv("WEB_QA_HOME", Path.home() / ".cache" / "web-qa-report")).expanduser().resolve()
    / "v2"
)
ENV = CACHE / ("py%d%d" % sys.version_info[:2])
PY = ENV / ("Scripts/python.exe" if WIN else "bin/python")
BIN = CACHE / "node_modules" / ".bin"
VERSION = "0.45.0"


def use_env():
    if sys.version_info < (3, 10):
        raise SystemExit("请使用 Python 3.10 或更高版本。")
    if PY.is_file() and Path(sys.prefix).resolve() != ENV.resolve():
        raise SystemExit(subprocess.call([str(PY), str(HERE / "qa.py"), *sys.argv[1:]]))


def cli():
    return shutil.which("agent-browser", path=str(BIN)) or shutil.which("agent-browser")


def version():
    if not cli():
        raise RuntimeError("找不到 agent-browser。请运行 setup。")
    return subprocess.check_output([cli(), "--version"], text=True, timeout=12).strip()


def setup(api_only=False):
    if sys.version_info < (3, 10):
        raise SystemExit("请使用 Python 3.10 或更高版本。")
    CACHE.mkdir(parents=True, exist_ok=True)
    if not PY.exists():
        venv.create(ENV, with_pip=True)
    subprocess.run(
        [
            str(PY),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "-r",
            str(HERE / "requirements.txt"),
        ],
        check=True,
    )
    if api_only:
        return subprocess.run([str(PY), str(HERE / "qa.py"), "doctor", "--api"], check=True).returncode
    if not cli() or version().split()[-1] != VERSION:
        npm = shutil.which("npm")
        if not npm:
            raise RuntimeError("请先准备 Node.js 与 npm。")
        subprocess.run(
            [
                npm,
                "install",
                "--no-audit",
                "--no-fund",
                "--prefix",
                str(CACHE),
                "agent-browser@" + VERSION,
            ],
            check=True,
        )
    check = [str(PY), str(HERE / "qa.py"), "doctor"]
    if subprocess.run(check, capture_output=True).returncode:
        subprocess.run([cli(), "install"], check=True)
    subprocess.run(check, check=True)


def install(host):
    folder = {"codex": ".agents", "claude": ".claude"}[host]
    dest = Path.home() / folder / "skills" / "web-qa-report"
    if not (ROOT / "SKILL.md").exists():
        raise RuntimeError("请从原始技能包安装。")
    if dest.exists() and dest.resolve() != ROOT:
        raise RuntimeError(f"已存在 {dest}。保留原目录，更新前请手动备份并移走。")
    setup()
    if dest.resolve() != ROOT:
        files = [
            "SKILL.md",
            "agents/openai.yaml",
            "references/plan.md",
            "references/api.md",
            "references/auth.md",
            "assets/api-demo.json",
            "references/setup.md",
            "assets/report.docx",
            "assets/demo.html",
            "assets/demo.json",
        ]
        files.extend(
            "scripts/" + x
            for x in [
                "browser.py",
                "api.py",
                "login.py",
                "openapi.py",
                "pytest_api.py",
                "demo.py",
                "plan.py",
                "qa",
                "qa.py",
                "read_prd.py",
                "report.py",
                "requirements.txt",
                "runtime.py",
            ]
        )
        if not all((ROOT / name).is_file() for name in files):
            raise RuntimeError("安装包缺少文件。请重新解压完整技能。")
        dest.mkdir(parents=True, exist_ok=False)
        for name in files:
            (dest / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, dest / name)
    print("安装完成", dest)

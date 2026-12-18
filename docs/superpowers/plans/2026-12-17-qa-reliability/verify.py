"""在临时源码副本中运行合成用例。失败时保留 pytest 退出码，不写入应用目录。"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
REVISION = "6eb6ac59cf530a9b06509080419638be28109b6c"
PARTS = ("agents", "tools", "utils", "config.py", "config", "xiaowo_web", "services",
         "database", "campus_kb", "knowledge", "tests")
SUFFIXES = {".py", ".sql", ".yaml", ".yml", ".json", ".tsv", ".spec"}
TEST = "qa_cases.py"


def prepare(where: Path, target: str):
    if target == "baseline":
        archive = where / "baseline.tar"
        subprocess.run(["git", "archive", "-o", str(archive), REVISION, "--", *PARTS],
                       check=True, cwd=ROOT)
        with tarfile.open(archive) as tar:
            for entry in tar:
                if entry.isfile() and Path(entry.name).suffix in SUFFIXES:
                    tar.extract(entry, where, filter="data")
        archive.unlink()
    else:
        names = subprocess.check_output(
            ["git", "ls-files", "-co", "--exclude-standard", "-z", "--", *PARTS], cwd=ROOT
        ).decode().split("\0")
        for name in filter(None, names):
            src = ROOT / name
            if src.suffix in SUFFIXES and src.is_file() and not src.is_symlink():
                (where / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, where / name)
    shutil.copyfile(HERE / TEST, where / TEST)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=["baseline", "working"])
    parser.add_argument("-k", help="pytest 用例筛选表达式")
    parser.add_argument("--controls", action="store_true", help="单独运行原有流式测试")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="xiaowa-qa-") as sandbox:
        dest = Path(sandbox)
        prepare(dest, args.target)
        env = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL", "TZ") if key in os.environ}
        env.update(HOME=sandbox, TMPDIR=sandbox, HF_HUB_OFFLINE="1",
                   TRANSFORMERS_OFFLINE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
        if args.controls:
            # 让原测试同样使用断网保护，并禁止后台的向量模型预热。
            (dest / "conftest.py").write_text("from qa_cases import offline\n", encoding="utf-8")
        suite = "tests/web/test_unified_streaming.py" if args.controls else TEST
        cmd = [sys.executable, "-B", "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider", suite]
        if args.k:
            cmd.extend(["-k", args.k])
        print(f"检查 {args.target} / {suite}", flush=True)
        return subprocess.run(cmd, cwd=dest, env=env).returncode


if __name__ == "__main__":
    raise SystemExit(main())

"""Set up the Linux application environment and the shared Ruff tools."""

import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / "bin" / "python"
DATA = ROOT / ".local" / "web-data"


def run(*args: str, cwd: Path = ROOT) -> None:
    subprocess.run(args, cwd=cwd, check=True)


def prepare_preview() -> None:
    """Create separate preview files, preserving edits on subsequent setup runs."""
    import yaml

    class IndentedYAMLDumper(yaml.SafeDumper):
        def increase_indent(self, flow=False, indentless=False):
            return super().increase_indent(flow, False)

    for directory in (DATA, DATA / "images", DATA / "log"):
        directory.mkdir(parents=True, exist_ok=True)
    suffixes = (".yaml", ".yml", ".json")
    options = DATA / "options.yaml"
    old_preview = DATA / "options2.yaml"
    if not any(options.with_suffix(suffix).exists() for suffix in suffixes):
        if old_preview.exists():
            content = old_preview.read_text(encoding="utf-8")
        else:
            example = ROOT / "dao/data/options_example.yaml"
            values = yaml.safe_load(example.read_text(encoding="utf-8"))
            values["homeassistant"]["address"] = "http://127.0.0.1:8123"
            content = yaml.dump(values, Dumper=IndentedYAMLDumper, allow_unicode=True, sort_keys=False)
        options.write_text(content, encoding="utf-8")
    secrets = DATA / "secrets.yaml"
    if not any(secrets.with_suffix(suffix).exists() for suffix in suffixes):
        secrets.write_text("{}\n")


def main() -> None:
    if sys.platform != "linux":
        raise SystemExit("Use the VS Code Dev Container or Linux/WSL for the application environment.")
    if sys.version_info < (3, 12):  # noqa: UP036 -- bootstrap may run before selecting the project interpreter
        raise SystemExit("Python 3.12 or newer is required; the Dev Container provides Python 3.14.")
    if not PYTHON.exists():
        if (ROOT / ".venv").exists():
            raise SystemExit("Existing .venv is not a Linux environment. Use a separate checkout or recreate it explicitly.")
        venv.EnvBuilder(with_pip=True).create(ROOT / ".venv")
    run(str(PYTHON), "-m", "pip", "install", "-r", "dao/requirements.txt", "-r", "requirements-test.txt")
    run(str(PYTHON), "-m", "pip", "check")
    run("npm", "ci", cwd=ROOT / "dao/webserver")
    run("npm", "run", "build", cwd=ROOT / "dao/webserver")
    run(str(PYTHON), str(Path(__file__).resolve()), "--prepare-preview")
    run(str(PYTHON), "scripts/develop.py", "setup")
    print("Development environment is ready. Next step: press F5 with 'Day Ahead: web preview' selected to open the application.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--prepare-preview"]:
        prepare_preview()
    else:
        main()

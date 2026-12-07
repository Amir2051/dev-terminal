import base64
import os
import subprocess
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "terminal-shell.sh"


def _hook_without_exec(destination: Path) -> Path:
    lines = SCRIPT.read_text().splitlines(keepends=True)
    destination.write_text("".join(lines[:-1]))
    return destination


def test_activity_reporter_is_exported_to_nested_bash(tmp_path):
    hook = _hook_without_exec(tmp_path / "hook.sh")
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; bash --noprofile --norc -c "type -t _dev_terminal_report_activity"', "test", str(hook)],
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    )
    assert result.stdout.strip() == "function"


def test_pytest_dispatch_uses_project_virtualenv(tmp_path):
    project = tmp_path / "sample-project"
    (project / ".git").mkdir(parents=True)
    python = project / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text('#!/usr/bin/env bash\nprintf "venv-python"; printf " <%s>" "$@"; printf "\\n"\n')
    python.chmod(0o755)
    hook = _hook_without_exec(tmp_path / "hook.sh")
    encoded_project = base64.b64encode(project.name.encode()).decode()
    env = os.environ.copy()
    env["DEV_TERMINAL_PROJECTS_DIR"] = str(tmp_path)
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; _dev_terminal_run_tool pytest "$2"', "test", str(hook), encoded_project],
        capture_output=True,
        text=True,
        env=env,
        check=True,
        timeout=5,
    )
    assert "Project: sample-project (" in result.stdout
    assert "venv-python <-m> <pytest> <-q>" in result.stdout


@pytest.mark.parametrize(
    ("tool_id", "expected_args"),
    [
        ("git-diff-check", ["diff", "--check"]),
        ("git-changed-files", ["diff", "--name-only"]),
        ("git-untracked", ["ls-files", "--others", "--exclude-standard"]),
        ("git-branches", ["branch", "--list"]),
        ("git-head-summary", ["--no-pager", "show", "--stat", "--oneline", "--decorate", "HEAD"]),
    ],
)
def test_new_git_inspection_tools_dispatch_exact_read_only_commands(tmp_path, tool_id, expected_args):
    project = tmp_path / "sample-project"
    (project / ".git").mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake_git = bin_dir / "git"
    fake_git.write_text("#!/usr/bin/env bash\nprintf 'git'; printf ' <%s>' \"$@\"; printf '\\n'\n")
    fake_git.chmod(0o755)
    hook = _hook_without_exec(tmp_path / "hook.sh")
    encoded_project = base64.b64encode(project.name.encode()).decode()
    env = os.environ.copy()
    env["DEV_TERMINAL_PROJECTS_DIR"] = str(tmp_path)
    env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")

    result = subprocess.run(
        ["bash", "-c", 'source "$1"; _dev_terminal_run_tool "$2" "$3"', "test", str(hook), tool_id, encoded_project],
        capture_output=True,
        text=True,
        env=env,
        check=True,
        timeout=5,
    )

    assert f"Project: sample-project ({project})" in result.stdout
    assert "git" + "".join(f" <{arg}>" for arg in expected_args) in result.stdout

#!/usr/bin/env python3
"""Write the package file from an "Add a package" issue and check it.

    package_from_issue.py --report REPORT.md

Reads the issue's body from the ISSUE_BODY environment variable, takes the
YAML from its "Package file" field, and writes it to
package_config/<owner>_<repo>.yaml. Then it runs check_package_config.py
--online on that file, as the pull request check would: a pull request that
a workflow opens doesn't start other workflows, so that check wouldn't run
on it.

REPORT.md gets the problems found, or the warnings, in Markdown for a comment
on the issue. On GitHub Actions the file's path and the package's name are
written to the step's outputs. Exit status 1 means the file wasn't written or
didn't pass.

The issue's body is untrusted: it's only parsed as YAML (safely), and the
file name comes from the repository URL, limited to safe characters.
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from check_package_config import CONFIG_DIR, expected_file_name  # noqa: E402

CHECK_SCRIPT = Path(__file__).parent / "check_package_config.py"
# The issue form renders its YAML field as a ```yaml block.
YAML_BLOCK = re.compile(r"^```ya?ml[ \t]*\n(.*?)^```[ \t]*$", re.MULTILINE | re.DOTALL)
SAFE_STEM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class Failure(Exception):
    pass


def package_yaml(body):
    match = YAML_BLOCK.search(body.replace("\r\n", "\n").replace("\r", "\n"))
    if not match or not match.group(1).strip():
        raise Failure("I couldn't find the package file. Put the YAML in the issue's **Package file** field.")
    return match.group(1).strip() + "\n"


def file_for(text):
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise Failure(f"The package file isn't valid YAML:\n\n```\n{e}\n```")
    if not isinstance(data, dict):
        raise Failure("The package file must be a YAML mapping of keys to values.")
    repo_url = data.get("repo_url")
    stem = expected_file_name(repo_url) if isinstance(repo_url, str) else None
    if not stem or not SAFE_STEM.fullmatch(stem):
        raise Failure("`repo_url` must be the repository's URL, such as `https://github.com/owner/repo`.")
    name = data.get("name")
    return CONFIG_DIR / f"{stem}.yaml", " ".join(name.split()) if isinstance(name, str) else stem


def check(path):
    """check_package_config.py's messages for this file, and whether it passed."""
    result = subprocess.run(
        [sys.executable, str(CHECK_SCRIPT), "--online", str(path)],
        capture_output=True,
        text=True,
        env={**os.environ, "GITHUB_ACTIONS": "false"},  # no annotations in the comment
    )
    messages = [
        line.removeprefix(f"{path}: ")
        for line in result.stdout.splitlines()
        if line.startswith(f"{path}: ")
    ]
    return result.returncode == 0, messages


def set_outputs(**values):
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as f:
            for key, value in values.items():
                f.write(f"{key}={value}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()

    try:
        text = package_yaml(os.environ.get("ISSUE_BODY", ""))
        path, name = file_for(text)
        if path.exists():
            repo = os.environ.get("GITHUB_REPOSITORY", "corsa-center/metrics_packages")
            raise Failure(
                f"`{path}` already exists, so this package is probably already on the dashboard. "
                f"To change it, edit [that file](https://github.com/{repo}/blob/main/{path}) "
                "with a pull request instead."
            )
        path.write_text(text, encoding="utf-8")
        passed, messages = check(path)
    except Failure as e:
        args.report.write_text(f"{e}\n\nEdit this issue to fix it, and I'll check it again.\n", encoding="utf-8")
        print(e)
        return 1

    listed = "".join(f"- {m}\n" for m in messages)
    if not passed:
        path.unlink()
        args.report.write_text(
            f"`{path}` has problems:\n\n{listed}\nEdit this issue to fix them, and I'll check it again.\n",
            encoding="utf-8",
        )
        print(listed)
        return 1

    args.report.write_text(f"Warnings, which don't stop it being added:\n\n{listed}" if messages else "", encoding="utf-8")
    set_outputs(file=path, name=name)
    print(f"{path} passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

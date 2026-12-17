#!/usr/bin/env python3
"""Change a package's preview_key from a "Change preview password" issue.

    preview_key_from_issue.py --report REPORT.md

Reads the issue's body from the ISSUE_BODY environment variable and takes the
YAML from its "Change" field: the package's repo_url and its new preview_key,
as the dashboard's form writes them. Finds the package file that lists that
repo_url, replaces its preview_key (and drops a leftover password_sha256),
and runs check_package_config.py on it.

Only preview_key changes: the file is edited as text, so its comments and
layout stay, then read back to make sure every other key is as it was.

REPORT.md gets the problems found, in Markdown for a comment on the issue.
On GitHub Actions the file's path, the package's name and the GitHub logins
of whoever added the package are written to the step's outputs. Exit status
1 means the file wasn't changed.

The issue's body is untrusted: it's only parsed as YAML (safely), and only a
preview_key that passes the checker's rules is written, from its parsed
values, never the issue's text.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).parent))
from check_package_config import CONFIG_DIR, normalized_repo_url, preview_key_problem, read_quietly  # noqa: E402
from package_from_issue import Failure, fenced, package_yaml, set_outputs  # noqa: E402

CHECK_SCRIPT = Path(__file__).parent / "check_package_config.py"
TOP_LEVEL_KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:")
# A GitHub login: letters, digits and single hyphens. Bots ("name[bot]") don't match.
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")
FROM_ISSUE = re.compile(r"^From #(\d+)\.$", re.MULTILINE)


def change_from(body):
    try:
        text = package_yaml(body)
    except Failure:
        raise Failure("I couldn't find the change. Put the YAML in the issue's **Change** field.")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise Failure(f"The change isn't valid YAML:\n\n{fenced(str(e))}")
    if not isinstance(data, dict) or set(data) != {"repo_url", "preview_key"}:
        raise Failure(
            "The change must have exactly `repo_url` and `preview_key`. "
            "Fill it in with the dashboard's **Change preview password** form."
        )
    if not isinstance(data["repo_url"], str) or not data["repo_url"].startswith("https://"):
        raise Failure("`repo_url` must be the repository's URL, such as `https://github.com/owner/repo`.")
    problem = preview_key_problem(data["preview_key"])
    if problem:
        raise Failure(f"The new preview key has a problem:\n\n{fenced(problem)}")
    return data["repo_url"], data["preview_key"]


def package_file(repo_url):
    wanted = normalized_repo_url(repo_url)
    for path in sorted(CONFIG_DIR.glob("*.yaml")):
        listed = read_quietly(path).get("repo_url")
        if isinstance(listed, str) and normalized_repo_url(listed) == wanted:
            return path
    raise Failure(
        "No package file lists that `repo_url`. Check it's the URL the package was added with; "
        "to add a package, use the dashboard's **Add a Package** form."
    )


def without_keys(text, keys):
    """text without the top-level keys named, each with its indented lines."""
    out, skipping = [], False
    for line in text.splitlines(keepends=True):
        match = TOP_LEVEL_KEY.match(line)
        if match:
            skipping = match.group(1) in keys
        elif line.strip() and not line[0].isspace() and not line.lstrip().startswith("#"):
            skipping = False  # something else at the top level ends the block
        if not skipping:
            out.append(line)
    return "".join(out)


def preview_key_lines(key):
    # Values already checked: base64url strings, quoted so none reads as a
    # number, and an integer.
    return (
        f'preview_key:\n  x25519: "{key["x25519"]}"\n'
        f'  salt: "{key["salt"]}"\n  iterations: {key["iterations"]}\n'
    )


def with_preview_key(text, key):
    """text with key as its preview_key, after the published: line if there is one."""
    text = without_keys(text, {"preview_key", "password_sha256"})
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    at = next((i + 1 for i, line in enumerate(lines) if TOP_LEVEL_KEY.match(line) and line.startswith("published")), len(lines))
    lines.insert(at, preview_key_lines(key))
    return "".join(lines)


def changed_file(path, key):
    old_text = path.read_text(encoding="utf-8")
    old = read_quietly(path)
    if not old:
        raise Failure(f"`{path}` can't be read as a package file. A maintainer will need to fix it.")
    if old.get("published", True) is not False:
        raise Failure(f"`{path}` is published, so its metrics are public and it has no preview password.")
    if old.get("preview_key") == key:
        raise Failure(f"`{path}` already has this preview key, so there's nothing to change.")
    new_text = with_preview_key(old_text, key)
    new = yaml.safe_load(new_text)
    expected = {k: v for k, v in old.items() if k not in ("preview_key", "password_sha256")}
    if not isinstance(new, dict) or {k: v for k, v in new.items() if k != "preview_key"} != expected or new.get("preview_key") != key:
        raise Failure(f"I couldn't change only the preview key in `{path}`. A maintainer will need to change it by hand.")
    return new_text, old.get("name")


def check(path):
    """check_package_config.py's messages for this file, and whether it passed.
    Not --strict: keys the file had before aren't this change's to fix."""
    result = subprocess.run(
        [sys.executable, str(CHECK_SCRIPT), str(path)],
        capture_output=True,
        text=True,
        env={**os.environ, "GITHUB_ACTIONS": "false"},
    )
    messages = [line.removeprefix(f"{path}: ") for line in result.stdout.splitlines() if line.startswith(f"{path}: ")]
    return result.returncode == 0, messages


def github(url):
    request = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "metrics-packages-change-preview-key",
        **({"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"} if os.environ.get("GITHUB_TOKEN") else {}),
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def added_by(path):
    """GitHub logins of whoever added the file: the author of the pull request
    that added it, or for a pull request opened from an "Add a package" issue,
    the issue's author; else the commit's author. Best effort: [] if unknown."""
    log = subprocess.run(
        ["git", "log", "--diff-filter=A", "--format=%H", "--", str(path)],
        capture_output=True, text=True,
    ).stdout.split()
    if not log:
        return []
    sha = log[-1]
    message = subprocess.run(["git", "log", "-1", "--format=%B", sha], capture_output=True, text=True).stdout
    api = f"https://api.github.com/repos/{os.environ.get('GITHUB_REPOSITORY', 'corsa-center/metrics_packages')}"
    logins = []
    try:
        for pull in github(f"{api}/commits/{sha}/pulls"):
            user = pull.get("user") or {}
            if user.get("type") == "User":
                logins.append(user.get("login"))
        issue = FROM_ISSUE.search(message)
        if issue:
            logins.append((github(f"{api}/issues/{issue.group(1)}").get("user") or {}).get("login"))
        if not logins:
            logins.append((github(f"{api}/commits/{sha}").get("author") or {}).get("login"))
    except (urllib.error.URLError, TimeoutError, ValueError, AttributeError) as e:
        print(f"Couldn't look up who added {path}: {e}")
    return list(dict.fromkeys(login for login in logins if isinstance(login, str) and LOGIN.fullmatch(login)))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()

    try:
        repo_url, key = change_from(os.environ.get("ISSUE_BODY", ""))
        path = package_file(repo_url)
        new_text, name = changed_file(path, key)
        path.write_text(new_text, encoding="utf-8")
        passed, messages = check(path)
        if not passed:
            listed = "".join(f"- {m}\n" for m in messages) or "- The check stopped without saying why.\n"
            raise Failure(f"`{path}` doesn't pass its checks with the new key:\n\n{fenced(listed)}\nA maintainer will look at it.")
    except Failure as e:
        args.report.write_text(f"{e}\n\nEdit this issue to fix it, and I'll check it again.\n", encoding="utf-8")
        print(e)
        return 1

    args.report.write_text("", encoding="utf-8")
    name = " ".join(name.split()) if isinstance(name, str) else path.stem
    set_outputs(file=path, name=name, added_by=" ".join(added_by(path)))
    print(f"{path} changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

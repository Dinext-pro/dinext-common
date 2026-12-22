"""Select Common CI groups and verify their test evidence."""

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from xml.etree import ElementTree

IMAGE_REPOSITORY = "ghcr.io/dinext-pro/common-ci-bench"
BROWSER_GROUPS = 10
IMAGE_INPUTS = (
    ".github/dinext-ci.json",
    ".github/workflows/common-ci-image.yml",
    ".github/ci/public-apps.json",
    ".github/ci/bench_tests.py",
    ".github/ci/common_bench.py",
    ".github/ci/common-bench.Dockerfile",
    "package.json",
    "pyproject.toml",
    "yarn.lock",
)


def allocate(items, weights, group_count):
    """Keep the original ordering inside each group, balancing by measured seconds."""
    if group_count < 1 or len(set(items)) != len(items):
        raise ValueError("Expected distinct tests and a positive group count")
    groups = [[] for _ in range(group_count)]
    totals = [0.0] * group_count
    positions = {item: index for index, item in enumerate(items)}
    def weight(item):
        return max(0.1, weights.get(item, 1.0))
    for item in sorted(items, key=weight, reverse=True):
        index = totals.index(min(totals))
        groups[index].append(item)
        totals[index] += weight(item)
    return [sorted(group, key=positions.get) for group in groups]


def junit_cases(path, *, reject_skipped):
    root = ElementTree.parse(path).getroot()
    cases = list(root.iter("testcase"))
    failures = ("failure", "error", "skipped") if reject_skipped else ("failure", "error")
    all_suites = list(root.iter("testsuite")) + list(root.iter("testsuites"))
    failed_counts = ("failures", "errors", "skipped") if reject_skipped else ("failures", "errors")
    if (
        root.tag not in {"testsuites", "testsuite"}
        or not cases
        or any(int(suite.attrib["tests"]) != sum(1 for _ in suite.iter("testcase"))
               for suite in all_suites if "tests" in suite.attrib)
        or any(case.find(tag) is not None for case in cases for tag in failures)
        or any(int(suite.get(count, 0)) for suite in all_suites for count in failed_counts)
    ):
        raise ValueError(f"Failing, empty or incomplete JUnit report: {path.name}")
    return root, cases


def browser_reports(paths, expected):
    specs = []
    for path in paths:
        root, _ = junit_cases(path, reject_skipped=True)
        files = {suite.attrib["file"] for suite in root.iter("testsuite") if suite.get("file")}
        if len(files) != 1:
            raise ValueError(f"JUnit report does not identify exactly one Cypress spec: {path.name}")
        specs.extend(files)
    if Counter(specs) != Counter(expected):
        raise ValueError(f"Unexpected Cypress report coverage: {specs}; expected {list(expected)}")


def verify_cases(report, expected, *, reject_skipped=False):
    _, cases = junit_cases(report, reject_skipped=reject_skipped)
    remaining = Counter(expected)
    actual = Counter()
    for case in cases:
        classname, name = case.attrib["classname"], case.attrib["name"]
        skipped_setup = re.fullmatch(r"setUp(?:Class|Module) \((.+)\)", name)
        if case.find("skipped") is not None and not classname and skipped_setup:
            skipped_ids = [test for test in remaining if test.startswith(skipped_setup[1] + ".")]
            if skipped_ids:
                for test in skipped_ids:
                    del remaining[test]
                continue
        actual[f"{classname}.{name}"] += 1
    if actual != remaining:
        raise ValueError(f"Incomplete JUnit coverage: {report.name}")


def verify_groups(directory, required, sha):
    for suite, count in required.items():
        for group in range(count):
            prefix = f"common-ci-{suite}-{group}-attempt-"
            attempts = [entry for entry in directory.glob(prefix + "*")
                        if entry.name.removeprefix(prefix).isdigit()]
            if not attempts:
                raise ValueError(f"Missing CI reports for {suite} group {group}")
            latest = max(attempts, key=lambda entry: int(entry.name.removeprefix(prefix)))
            marker = latest / "passed.json"
            expected = {"sha": sha, "suite": suite, "group": group}
            reports = list(latest.glob("*.xml"))
            if not marker.is_file() or json.loads(marker.read_text()) != expected or not reports:
                raise ValueError(f"Missing current successful result from {latest.name}")
            for report in reports:
                junit_cases(report, reject_skipped=suite != "unit")


def input_key(root, paths=IMAGE_INPUTS):
    content = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in sorted(paths)}
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def resolve_images(receipt, root):
    """Use a prepared image pair only when both exact digests are available."""
    if not receipt:
        return {}
    try:
        record = json.loads(receipt)
        if record.get("key") != input_key(root):
            return {}
        images = {profile: record[profile] for profile in ("unit", "acceptance")}
        reference = re.escape(IMAGE_REPOSITORY) + r"@sha256:[a-f0-9]{64}"
        if any(not re.fullmatch(reference, image) for image in images.values()):
            return {}
    except (AttributeError, KeyError, TypeError, ValueError, FileNotFoundError):
        return {}

    for image in images.values():
        result = subprocess.run(["docker", "manifest", "inspect", image], capture_output=True,
                                check=False, timeout=15)
        if result.returncode:
            return {}
    return images


def main():
    source = Path(__file__).resolve().parents[2]
    if sys.argv[1] == "key":
        print(input_key(source))
    elif sys.argv[1] == "resolve":
        try:
            images = resolve_images(os.getenv("COMMON_CI_IMAGES"), source)
        except (OSError, subprocess.TimeoutExpired):
            images = {}
        with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
            for profile in ("unit", "acceptance"):
                print(f'{profile}={images.get(profile, "")}', file=output)
        print("Using prepared Bench images" if images else "Using fresh Bench setup")
    elif sys.argv[1] == "verify":
        modes = {"unit": {"unit": 4}, "acceptance": {"browser": BROWSER_GROUPS, "server": 3}}
        verify_groups(Path(sys.argv[3]), modes[sys.argv[2]], os.environ["GITHUB_SHA"])
    else:
        raise SystemExit("Expected key, resolve or verify")


if __name__ == "__main__":
    main()

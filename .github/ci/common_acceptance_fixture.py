"""Share the synthetic, freshly installed candidate site within one CI run."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from common_bench import APP, BENCH, INPUTS, Bench, candidate_sha, restore
from parallel_ci import input_key

DATABASE = "acceptance.sql.gz"
PUBLIC_FILES = "acceptance-public.tgz"
PRIVATE_FILES = "acceptance-private.tgz"
MANIFEST = "acceptance-revision.json"


def revision(source):
    return {"sha": candidate_sha(source), "key": input_key(source)}


def prepare_acceptance_fixture(source, destination):
    bench = restore(source, "acceptance")
    bench.site("execute", "erpnext.setup.utils.before_tests")
    with TemporaryDirectory() as directory:
        bench.site(
            "backup", "--with-files", "--compress",
            "--backup-path-db", destination / DATABASE,
            "--backup-path-files", destination / PUBLIC_FILES,
            "--backup-path-private-files", destination / PRIVATE_FILES,
            "--backup-path-conf", Path(directory) / "site-config.json",
        )
    if not all((destination / archive).is_file() for archive in (DATABASE, PUBLIC_FILES, PRIVATE_FILES)):
        raise RuntimeError("Incomplete synthetic site backup")
    (destination / MANIFEST).write_text(json.dumps(revision(source)) + "\n")


def restore_acceptance_fixture(source, directory):
    marker = json.loads((directory / MANIFEST).read_text())
    if marker != revision(source):
        raise RuntimeError("The acceptance database belongs to a different CI revision")
    bench = Bench(BENCH, INPUTS)
    checkout = BENCH / "apps" / APP
    bench.run("git", "-c", f"safe.directory={source}", "fetch", "--no-tags", "--depth=1", source, "HEAD", cwd=checkout)
    bench.run("git", "checkout", "--detach", marker["sha"], cwd=checkout)
    bench.site(
        "restore", directory / DATABASE, "--db-root-password", "ci", "--force",
        "--with-public-files", directory / PUBLIC_FILES, "--with-private-files", directory / PRIVATE_FILES,
    )
    bench.site("set-config", "allow_tests", "true")
    bench.run("bench", "build", "--app", APP)
    bench.site("execute", "frappe.ping")
    return bench

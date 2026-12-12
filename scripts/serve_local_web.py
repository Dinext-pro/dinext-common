"""Run the local web profile with native Python source notifications."""

import os
import sys
from importlib.util import find_spec
from pathlib import Path


def main():
	bind = os.environ.get("GUNICORN_BIND")
	if not bind:
		raise SystemExit("Set GUNICORN_BIND to the private address used by the Bench Nginx upstream.")

	command = [
		sys.executable,
		"-m",
		"watchdog.watchmedo",
		"auto-restart",
		"--recursive",
		"--patterns=*.py",
		"--ignore-directories",
		"--ignore-patterns=*/test_*.py;*/__pycache__/*;*/node_modules/*",
		"--debounce-interval=0.5",
		"--signal=SIGTERM",
		"--kill-after=30",
	]
	for name in Path("apps.txt").read_text().splitlines():
		name = name.strip()
		if not name.isidentifier():
			continue
		spec = find_spec(name)
		if spec and spec.submodule_search_locations:
			command.extend(f"--directory={path}" for path in spec.submodule_search_locations)
	command.extend(
		[
			"--",
			sys.executable,
			"-m",
			"gunicorn",
			"--config",
			str(Path(__file__).resolve().with_name("localhost_web_gunicorn.py")),
			"--bind",
			bind,
			"frappe.app:application",
		]
	)
	os.execv(sys.executable, command)


if __name__ == "__main__":
	main()

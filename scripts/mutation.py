import argparse
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SOURCE_DIR = ROOT_DIR / "src"
MUTANTS_DIR = ROOT_DIR / "mutants"
RESULT_LINE = re.compile(r"^\s+(?P<name>\S+): (?P<status>.+)$")
KILLED = frozenset({"killed", "timeout", "caught by type check", "segfault"})
NOT_COUNTED = frozenset({"skipped"})
NO_MUTANTS = "Filtered for specific mutants, but nothing matches"


@dataclass(frozen=True)
class Target:
    module: str
    is_package: bool

    @property
    def pattern(self) -> str:
        return f"{self.module}.*"

    def owns(self, mutant: str) -> bool:
        if not mutant.startswith(f"{self.module}."):
            return False
        return self.is_package or "." not in mutant.removeprefix(f"{self.module}.")


def to_target(raw: str) -> Target:
    path = (ROOT_DIR / raw).resolve()
    if not path.exists() or not path.is_relative_to(SOURCE_DIR):
        sys.exit(f"mutation: {raw} is not a path under src")
    relative = path.relative_to(SOURCE_DIR)
    if path.is_dir():
        return Target(".".join(relative.parts), is_package=True)
    if relative.name == "__init__.py":
        return Target(".".join(relative.parent.parts), is_package=False)
    return Target(".".join(relative.with_suffix("").parts), is_package=False)


def mutmut(*args: str) -> str:
    executable = shutil.which("mutmut") or "mutmut"
    result = subprocess.run([executable, *args], cwd=ROOT_DIR, capture_output=True, text=True, check=False)  # noqa: S603
    if NO_MUTANTS in result.stderr:
        return ""
    if result.returncode != 0:
        print(result.stdout.replace("\r", "\n"), result.stderr, sep="\n")
        sys.exit(f"mutation: mutmut {args[0]} failed with exit code {result.returncode}")
    return result.stdout


def statuses(targets: list[Target]) -> dict[str, str]:
    found: dict[str, str] = {}
    for line in mutmut("results", "--all", "true").splitlines():
        match = RESULT_LINE.match(line)
        if match and any(target.owns(match["name"]) for target in targets):
            found[match["name"]] = match["status"]
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description="Mutation-test the given paths and gate on the score.")
    _ = parser.add_argument(
        "paths", nargs="+", help="files or packages relative to the repo root, e.g. src/reader/users"
    )
    _ = parser.add_argument("--min", type=float, default=90.0, help="minimum score in percent")
    args = parser.parse_args()
    raw_paths: list[str] = args.paths  # pyright: ignore[reportAny]
    minimum: float = args.min  # pyright: ignore[reportAny]

    targets = [to_target(raw) for raw in raw_paths]
    shutil.rmtree(MUTANTS_DIR, ignore_errors=True)
    started = time.monotonic()
    _ = mutmut("run", "--max-children", "1", *(target.pattern for target in targets))
    elapsed = time.monotonic() - started
    found = statuses(targets)

    counted = {name: status for name, status in found.items() if status not in NOT_COUNTED}
    killed = sum(status in KILLED for status in counted.values())
    score = 100.0 if not counted else 100 * killed / len(counted)
    print(f"mutation score: {score:.1f}% ({killed} killed / {len(counted)} mutants), minimum {minimum:g}%")
    print(f"mutmut run took {elapsed:.0f}s")
    for name, status in sorted(counted.items()):
        if status not in KILLED:
            print(f"  {status}: {name}\n    make mutation-show name='{name}'")
    return 0 if score >= minimum else 1


if __name__ == "__main__":
    sys.exit(main())

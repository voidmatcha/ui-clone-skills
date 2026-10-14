"""`python -m ui_clone.fast <recon|gpu|qa|repair-plan|completion|routes|stamp> ...` entry point."""

from __future__ import annotations

import sys

USAGE = """usage:
  python -m ui_clone.fast recon <url> <component> <session> [options]
  python -m ui_clone.fast gpu <impl-url> <component> <session> [options]
  python -m ui_clone.fast qa <ref-url> <impl-url> <component> <session> [options]
  python -m ui_clone.fast repair-plan <ref-url> <impl-url> <component> <session> [options]
  python -m ui_clone.fast completion <component> [--ref-root <dir>]   (final tier, after the motion checks)
  python -m ui_clone.fast routes <ref-url> <impl-url> <component> <session> [options]
  python -m ui_clone.fast stamp [--root <dir>]   (checker build stamp JSON of this checkout or <dir>)
Run a subcommand with --help for its options."""


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"-h", "--help"}:
        print(USAGE)
        return 0 if args else 2
    command, rest = args[0], args[1:]
    if command == "recon":
        from ui_clone.fast import recon

        return recon.main(rest)
    if command == "qa":
        from ui_clone.fast import qa

        return qa.main(rest)
    if command == "gpu":
        from ui_clone.fast import gpu

        return gpu.main(rest)
    if command == "repair-plan":
        from ui_clone.fast import repair_plan

        return repair_plan.main(rest)
    if command == "completion":
        from ui_clone.fast import completion

        return completion.main(rest)
    if command == "routes":
        from ui_clone.fast import routes

        return routes.main(rest)
    if command == "stamp":
        from ui_clone import build_stamp

        return build_stamp.main(rest)
    print(f"unknown subcommand: {command}\n{USAGE}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

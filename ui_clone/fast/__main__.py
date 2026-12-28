"""`python -m ui_clone.fast <inspect|motion|compare|clone|recon|gpu|qa|held|motion-loop|native-trace|state-check|slice|repair-plan|repair-cycle|candidate-qa|completion|routes|stamp> ...` entry point."""

from __future__ import annotations

import sys

USAGE = """usage:
  python -m ui_clone.fast inspect <url> [--out <dir>]
  python -m ui_clone.fast motion <url> --selector <css> [--against <url>] [--out <dir>]
  python -m ui_clone.fast compare <ref-url> <impl-url> [--impl-root <dir>] [--out <dir>]
  python -m ui_clone.fast clone <url> [--section <selector-or-index>] [--out <dir>]  (agent handoff)
  python -m ui_clone.fast recon <url> <component> <session> [options]
  python -m ui_clone.fast gpu <impl-url> <component> <session> [options]
  python -m ui_clone.fast qa <ref-url> <impl-url> <component> <session> [options]
  python -m ui_clone.fast state-check <source-origin> [current-origin] [--candidate <origin>] --plan <file> --out <new-dir>
  python -m ui_clone.fast motion-loop <plan> [--target <id> --plan-sha256 <digest> --out <dir> ...]
  python -m ui_clone.fast native-trace <ref-url> <impl-url> --selector <css> (--wheel <deltas> | --hover <css>) --out <dir>
  python -m ui_clone.fast held <ref-url> <impl-url> (--from <fast-qa.json> | --offsets <y,...>) --out <dir>   (why a slice failed)
  python -m ui_clone.fast slice <ref-url> <impl-url> <component> <session> --width <px> --offset <y> --impl-root <dir>
  python -m ui_clone.fast repair-cycle <protocol> <baseline> <candidate>... --protocol-sha256 <hash> --out <file>
  python -m ui_clone.fast candidate-qa <protocol> <baseline> <candidate>... --protocol-sha256 <hash> --component <name> --session <name> --out <file>
  python -m ui_clone.fast repair-plan <ref-url> <impl-url> <component> <session> [options]
  python -m ui_clone.fast completion <component> [--ref-root <dir>] [--impl-root <dir>] [--criteria] [--require-experience <spec-sha256>]   (final tier, after the motion checks)
  python -m ui_clone.fast routes <ref-url> <impl-url> <component> <session> [options]
  python -m ui_clone.fast stamp [--root <dir>]   (checker build stamp JSON of this checkout or <dir>)
Run a subcommand with --help for its options."""


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"-h", "--help"}:
        print(USAGE)
        return 0 if args else 2
    command, rest = args[0], args[1:]
    if command in {"inspect", "compare", "clone"}:
        from ui_clone.fast import quick

        return quick.main(args)
    if command == "motion":
        from ui_clone.fast import motion

        return motion.main(rest)
    if command == "recon":
        from ui_clone.fast import recon

        return recon.main(rest)
    if command == "qa":
        from ui_clone.fast import qa

        return qa.main(rest)
    if command == "state-check":
        from ui_clone.fast import state_check

        return state_check.main(rest)
    if command == "motion-loop":
        from ui_clone.fast import motion_loop

        return motion_loop.main(rest)
    if command == "native-trace":
        from ui_clone.fast import native_trace

        return native_trace.main(rest)
    if command == "held":
        from ui_clone.fast import held

        return held.main(rest)
    if command == "slice":
        from ui_clone.fast import slice

        return slice.main(rest)
    if command == "gpu":
        from ui_clone.fast import gpu

        return gpu.main(rest)
    if command == "repair-cycle":
        from ui_clone.fast import repair_cycle

        return repair_cycle.main(rest)
    if command == "candidate-qa":
        from ui_clone.fast import candidate_qa

        return candidate_qa.main(rest)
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

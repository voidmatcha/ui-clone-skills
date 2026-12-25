"""Fresh-workspace shortcuts for independent inspection and URL comparison."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from ui_clone.fast import qa, recon
from ui_clone.fast.command_inputs import validate_url


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog='ui-clone')
    commands = result.add_subparsers(dest='command', required=True)
    inspect = commands.add_parser('inspect', help='inspect a URL into a fresh evidence directory')
    inspect.add_argument('url')
    inspect.add_argument('--widths', default='1440,768,390')
    clone = commands.add_parser('clone', help='prepare a measured handoff for the ui-reverse-engineering skill')
    clone.add_argument('url')
    clone.add_argument('--section', help='one measured selector, section slug or zero-based index')
    clone.set_defaults(widths='1440,768,390')
    compare = commands.add_parser('compare', help='compare two live URLs')
    compare.add_argument('url')
    compare.add_argument('implementation_url')
    compare.add_argument('--scope', choices=('desktop', 'responsive'), default='desktop')
    compare.add_argument('--impl-root')
    for command in (inspect, clone, compare):
        command.add_argument('--out', help='new output directory; existing paths are rejected')
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    token = uuid4().hex[:12]
    output = Path(args.out or f'tmp/ui-clone/{args.command}-{token}').expanduser().resolve()
    try:
        validate_url(args.url)
        source = None
        if args.command == 'clone' and args.section is not None and not args.section.strip():
            raise ValueError('--section cannot be empty')
        if args.command == 'compare':
            validate_url(args.implementation_url)
            if args.impl_root:
                source = Path(args.impl_root).expanduser().resolve()
                if not source.is_dir():
                    raise ValueError('--impl-root must be an existing implementation directory')
            widths, bands = qa.acceptance_widths(args.scope)
        else:
            widths = [int(w.strip()) for w in args.widths.split(',')]
            if not widths or any(w <= 0 for w in widths):
                raise ValueError('--widths must contain positive integers')
            widths = list(dict.fromkeys(widths))
            bands = []
        # Atomic creation prevents mixing attempts and preserves existing evidence.
        output.mkdir(parents=True, exist_ok=False)
    except (ValueError, OSError) as exc:
        print(f'{args.command}: {exc}', file=sys.stderr)
        return 2
    ref_root = output / 'ref'
    session = f'quick-{token}'
    intent = {'inspect': 'decode', 'clone': 'clone', 'compare': 'capture'}[args.command]
    recon_args = [args.url, 'page', session + '-ref', '--intent', intent,
                  '--ref-root', str(ref_root), '--widths', ','.join(map(str, widths))]
    record: dict[str, Any] = {
        'schemaVersion': 1, 'command': args.command, 'output': str(output),
        'referenceUrl': args.url, 'wholeCloneCertified': False,
        'diagnosticOnly': source is None,
        'artifacts': {'recon': str(ref_root / 'page' / 'recon.json')},
    }
    code = 2
    try:
        code = recon.main(recon_args)
        path = Path(record['artifacts']['recon'])
        if args.command == 'clone' and (code == 0 or path.is_file()):
            manifest = json.loads(path.read_text(encoding='utf-8'))
            survey = manifest.get('entrySurvey')
            if isinstance(survey, dict):
                record['entrySurvey'] = survey
                record['artifacts']['entrySurvey'] = manifest['artifacts']['entrySurvey']
            review = (not isinstance(survey, dict) or survey.get('reviewRequired') is not False
                      or bool(manifest.get('gateSuspect')))
            if review and manifest.get('captureStatus') not in ('error', 'blocked', 'incomplete'):
                record.update(stage='entry-review', implementationBuilt=False, nextStep=(
                    'Review first-visit evidence before building. Record the initial state, reviewed input, '
                    'and observed effect or route change. Keep unreached states unverified.'))
            if code == 0:
                sections = manifest.get('sections', [])
                if args.section is not None:
                    sections = [row for row in sections if args.section in (
                        row.get('selector'), row.get('slug'), str(row.get('index')),
                    )]
                    if len(sections) != 1 or not sections[0].get('specPath'):
                        raise ValueError('--section must match one measured section with a spec. Check recon.json')
                record.update(skill='ui-reverse-engineering', implementationBuilt=False,
                              scope='page' if args.section is None else 'section', sections=sections)
                if not review:
                    record.update(stage='handoff', nextStep=(
                        'Build from the measured specs in React and Tailwind. Verify rendered states and motion.'))
            if 'nextStep' in record:
                print(record['nextStep'])
        if code == 0 and args.command == 'compare':
            code = qa.run_qa(
                args.url, args.implementation_url, 'page', session + '-qa',
                ref_root=ref_root, widths_override=None,
                slice_threshold=qa.DEFAULT_SLICE_THRESHOLD, ssim_threshold=qa.DEFAULT_SSIM_THRESHOLD,
                impl_root=source, band_widths=bands, jobs=1, scope=args.scope,
                diagnostic_only=source is None,
            )
            stem = 'fast-qa-iteration' if source is None else 'fast-qa'
            record['artifacts']['comparison'] = str(ref_root / 'page' / f'{stem}.json')
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as exc:
        record['error'] = str(exc)
        print(f'{args.command}: {exc}', file=sys.stderr)
        code = 2
    record['exitCode'] = code
    (output / 'result.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
    print(f'Evidence: {output / "result.json"}')
    return code


if __name__ == '__main__':
    raise SystemExit(main())

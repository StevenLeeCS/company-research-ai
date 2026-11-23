"""Local-agent task preparation and report export."""
import argparse
import json
from pathlib import Path
import sys

from .batch import prepare_batch, export_batch
from .errors import TaskError


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise TaskError('invalid_arguments', 'arguments', message)


def parser():
    root = Parser(description='English company research: prepare tasks, validate and export reports.')
    commands = root.add_subparsers(dest='command', required=True)
    prepare = commands.add_parser('prepare-batch', help='Prepare one company or a company CSV')
    source = prepare.add_mutually_exclusive_group(required=True)
    source.add_argument('--input', type=Path, help='One company, UTF-8 JSON')
    source.add_argument('--csv', type=Path, help='Company CSV')
    prepare.add_argument('--out-dir', type=Path, help='New output directory; defaults to results/date_batchNN')
    prepare.add_argument('--as-of', help='Research cutoff YYYY-MM-DD; defaults to today in Asia/Shanghai')
    prepare.add_argument('--encoding', default='utf-8-sig', help='CSV encoding: utf-8-sig or gb18030')
    prepare.add_argument('--supplementary-file', type=Path, help='UTF-8 supplementary material for one company')
    prepare.add_argument('--prompt-file', type=Path, help='Custom prompt, versioned by content across batches')
    export = commands.add_parser('export-batch', help='Validate records and export report/process JSON and HTML')
    export.add_argument('--batch', type=Path, required=True, help='batch.json in the prepared batch')
    return root


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    report = {'ok':False, 'command':None, 'errors':[], 'warnings':[], 'artifacts':{}}
    try:
        args = parser().parse_args(argv)
        report['command'] = args.command
        if args.command == 'prepare-batch':
            report.update(prepare_batch(args.csv or args.input, kind='csv' if args.csv else 'json',
                out_dir=args.out_dir, as_of=args.as_of, encoding=args.encoding,
                supplementary_file=args.supplementary_file, prompt_file=args.prompt_file))
        else:
            report.update(export_batch(args.batch))
        code = 0 if report['ok'] else 2
    except TaskError as exc:
        report.update(ok=False, artifacts={})
        report['errors'].append(exc.issue())
        code = exc.exit_code
    except OSError as exc:
        report.update(ok=False, artifacts={})
        report['errors'].append({'code':'io_error','path':'$','message':str(exc)})
        code = 3
    print(json.dumps(report, ensure_ascii=False, allow_nan=False))
    return code


if __name__ == '__main__':
    raise SystemExit(main())

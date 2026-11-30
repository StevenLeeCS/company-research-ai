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
    root = Parser(description='公司海外业务研究：准备任务、校验并导出报告。')
    commands = root.add_subparsers(dest='command', required=True)
    commands.add_parser('auto', help='通过本机 Codex 自动研究公司名单')
    prepare = commands.add_parser('prepare-batch', help='准备单公司或 CSV 名单的研究任务')
    source = prepare.add_mutually_exclusive_group(required=True)
    source.add_argument('--input', type=Path, help='单公司 UTF-8 JSON')
    source.add_argument('--csv', type=Path, help='公司 CSV 名单')
    prepare.add_argument('--out-dir', type=Path, help='新批次目录，默认 results/日期_批次NN')
    prepare.add_argument('--as-of', help='研究截至日 YYYY-MM-DD，默认上海当天')
    prepare.add_argument('--encoding', default='utf-8-sig', help='CSV 编码：utf-8-sig 或 gb18030')
    prepare.add_argument('--supplementary-file', type=Path, help='单公司 UTF-8 补充文本')
    prepare.add_argument('--prompt-file', type=Path, help='自定义提示词文件，按内容版本跨批次共享')
    export = commands.add_parser('export-batch', help='逐公司校验、保留失败记录并分类导出 JSON/HTML')
    export.add_argument('--batch', type=Path, required=True, help='批次目录的 batch.json')
    catalog = commands.add_parser('catalog', help='生成跨批次的本地成果总目录')
    catalog.add_argument('--results-dir', type=Path, default=Path('results'), help='存放各批次的目录')
    pack = commands.add_parser('pack', help='将所选批次的公开报告 HTML 和 JSON 合成一个 ZIP')
    pack.add_argument('--results-dir', type=Path, default=Path('results'), help='存放各批次的目录')
    pack.add_argument('--batch', action='append', required=True, help='批次文件夹名，可重复指定')
    pack.add_argument('--output', type=Path, required=True, help='尚不存在的 ZIP 文件')
    return root


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    arguments = sys.argv[1:] if argv is None else list(argv)
    if arguments and arguments[0] == 'auto':
        from .auto_batch import main as auto_main
        return auto_main(arguments[1:])
    report = {'ok':False, 'command':None, 'errors':[], 'warnings':[], 'artifacts':{}}
    try:
        args = parser().parse_args(arguments)
        report['command'] = args.command
        if args.command == 'prepare-batch':
            report.update(prepare_batch(args.csv or args.input, kind='csv' if args.csv else 'json',
                out_dir=args.out_dir, as_of=args.as_of, encoding=args.encoding,
                supplementary_file=args.supplementary_file, prompt_file=args.prompt_file))
        elif args.command == 'catalog':
            from .catalog import create_catalog
            report.update(create_catalog(args.results_dir))
        elif args.command == 'pack':
            from .catalog import pack_reports
            report.update(pack_reports(args.results_dir, args.batch, args.output))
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

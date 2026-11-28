import argparse
import json
import os
from pathlib import Path

from .shelf_tags.service import import_shelf_tags
from .bakery_registry.export import export_donation_round_csv
from .bakery_registry.service import donation_register_history, sign_donation_round
from .bakery_registry.settlement import read_settlement, settlement_history, sign_settlement, summarize_settlement
from .bakery_registry.storage import DonationRegister
from .settings import DEFAULT_BUDGET, TITLE
from .workflow import DonationRoundDesk


def build_parser():
    parser = argparse.ArgumentParser(prog='breadshare', description=TITLE)
    parser.add_argument('--data', type=Path, help='带原始记录与回执的输入目录')
    parser.add_argument('--state', type=Path, default=Path(os.environ.get('APP_STATE', '.state')) / 'registrar.sqlite3')
    commands = parser.add_subparsers(dest='task', required=True)
    commands.add_parser('inbox', help='接收和隔离统计')
    commands.add_parser('backcheck', help='按时间窗口对比历史基线')
    commands.add_parser('history', help='查看签发历史')
    detail = commands.add_parser('ticket', help='查看单据的模型和复核证据')
    detail.add_argument('key')
    shelf_tag_intake = commands.add_parser('check-csv', help='校验外部数据并列出故障行')
    shelf_tag_intake.add_argument('file', type=Path)
    draw = commands.add_parser('plan', help='生成待签发计划')
    draw.add_argument('--budget', type=int, default=DEFAULT_BUDGET)
    draw.add_argument('--export', type=Path)
    draw.add_argument('--summary', dest='compact', action='store_true')
    settle = commands.add_parser('settle', help='按截止时点结算转赠增量')
    settle.add_argument('--budget', type=int, default=DEFAULT_BUDGET)
    settle.add_argument('--cutoff', help='ISO 时间，含时区偏移；缺省为冻结时刻')
    settle.add_argument('--summary', dest='compact', action='store_true')
    settlements = commands.add_parser('settlements', help='查看结算签发历史')
    settlements.add_argument('--limit', type=int, default=30)
    issue = commands.add_parser('publish', help='用已审计划摘要和台账版本签发')
    issue.add_argument('--budget', type=int, default=DEFAULT_BUDGET)
    issue.add_argument('--expect', type=int, required=True)
    issue.add_argument('--document', required=True)
    issue.add_argument('--operator', required=True)
    sign = commands.add_parser('sign-settlement', help='签发已冻结算单')
    sign.add_argument('--budget', type=int, default=DEFAULT_BUDGET)
    sign.add_argument('--cutoff')
    sign.add_argument('--expect', type=int, required=True)
    sign.add_argument('--document', required=True)
    sign.add_argument('--operator', required=True)
    read = commands.add_parser('settlement', help='读取已签发的结算版本')
    read.add_argument('version', type=int)
    return parser


def present_plan(donation_round_desk, args):
    data = donation_round_desk.preview_donation_round(args.budget)
    if args.export:
        args.export.write_text(export_donation_round_csv(data['plan']), encoding='utf-8')
    if args.compact:
        return {'document': data['document'], 'model': data['model'], 'audit': data['plan']['audit'],
                'backcheck': data['backcheck']['overall'], 'metric': data['backcheck']['metric']}
    return data


def parse_cutoff(text):
    from datetime import datetime
    if text is None:
        return None
    moment = datetime.fromisoformat(text)
    if moment.utcoffset() is None:
        raise ValueError('settlement_cutoff_timezone_required')
    return moment


def present_settlement(donation_round_desk, args):
    data = donation_round_desk.settlement_preview(args.budget, parse_cutoff(args.cutoff))
    if args.compact:
        statement = data['statement']
        return {'document': data['document'], 'cutoff': statement['cutoff'], 'budget': statement['budget'],
                'counts': statement['counts'], 'booked': statement['booked'], 'pending': statement['pending'],
                'certified': statement['certified'], 'dataset': data['dataset']}
    return data


def run(args):
    if args.task == 'check-csv':
        result = import_shelf_tags(args.file.read_text(encoding='utf-8-sig'))
        return {'accepted': len(result.records), 'retries': result.shelf_tag_retries,
                'rejected': [{'line': row.line, 'key': row.key, 'reason': row.reason} for row in result.shelf_tag_rejections]}
    if args.task == 'history':
        return donation_register_history(DonationRegister(args.state))
    if args.task == 'settlements':
        return settlement_history(DonationRegister(args.state), args.limit)
    if args.task == 'settlement':
        data = read_settlement(DonationRegister(args.state), args.version)
        if data is None:
            raise ValueError('unknown_settlement_version')
        return {'release': data['settlement'], **summarize_settlement(data['statement'])}
    donation_round_desk = DonationRoundDesk(args.data) if args.data else DonationRoundDesk()
    if args.task == 'inbox':
        return donation_round_desk.survey()
    if args.task == 'backcheck':
        return donation_round_desk.handoff_check_report.serialize()
    if args.task == 'ticket':
        result = donation_round_desk.detail(args.key)
        if result is None:
            raise ValueError('unknown_ticket')
        return result
    if args.task == 'plan':
        return present_plan(donation_round_desk, args)
    if args.task == 'settle':
        return present_settlement(donation_round_desk, args)
    if args.task == 'sign-settlement':
        preview = donation_round_desk.settlement_preview(args.budget, parse_cutoff(args.cutoff))
        return sign_settlement(DonationRegister(args.state), preview['statement'], args.document, args.expect, args.operator)
    return sign_donation_round(DonationRegister(args.state), donation_round_desk.donation_round(args.budget), args.document, args.expect, args.operator)


def main():
    parser = build_parser()
    try:
        print(json.dumps(run(parser.parse_args()), ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, OSError) as exc:
        parser.exit(2, f'{exc}\n')


if __name__ == '__main__':
    main()

"""Convert processed QQ records to readable, model-facing text."""

from datetime import datetime
from zoneinfo import ZoneInfo

from sakubot.message_tail import section
from sakubot.prompt_text import fields, line

from .semantics import verified_display


ZONE = ZoneInfo('Asia/Shanghai')
GROUP_ROLES = {'owner': '群主', 'admin': '群管理员', 'member': '群成员'}


def sender_display(message):
    if message.get('is_notice'):
        return 'QQ平台事件'
    name = line(message.get('sender_name') or '')
    if not name or name == str(message.get('sender_id', '')):
        name = '未取得名称的发送者'
    badges = []
    if message.get('is_owner'):
        badges.append('主人')
    if message.get('is_self'):
        badges.append('机器人')
    role = GROUP_ROLES.get(message.get('sender_role')) if str(message.get('session_id', '')).lower().startswith('group:') else None
    if role:
        badges.append(role)
    return name[:120] + ('（' + '、'.join(badges) + '）' if badges else '')


def message_text(message):
    parts = message.get('parts')
    if not parts:
        return str(message.get('text') or '')[:100000]
    rendered = []
    for part in parts:
        text = str(part.get('text') or '')
        if part.get('type') == 'reply' and not text:
            text = '[回复消息]'
        rendered.append(text)
    return ''.join(rendered)[:100000]


def conversation_details(message, *, external=False):
    group = str(message['session_id']).lower().startswith('group:')
    return fields([
        ('会话', 'QQ ' + ('外部' if external else '') + ('群聊' if group else '私聊')),
        ('发送者', sender_display(message)),
    ])


def conversation_tail(message, *, external=False, expose_message_id=True, spoof_protection=True):
    group = str(message['session_id']).lower().startswith('group:')
    rows = [
        ('session', '会话', 'QQ ' + ('外部' if external else '') + ('群聊' if group else '私聊')),
        ('sender', '发送者', sender_display(message)),
    ]
    identities = {
        'session': str(message['session_id']).lower(),
        'sender': str(message.get('sender_id', '')),
    }
    mid = str(message.get('message_id') or '').strip()
    if expose_message_id and mid:
        rows.append(('message_id', '消息 ID', mid))
    if spoof_protection:
        verified = verified_display(message.get('verified_components') or [])
        if verified:
            rows.append(('verified_components', '已验证组件', verified))
    return [section('source', rows, source='qq', identities=identities)]


def format_messages(messages):
    rows = []
    remaining = 12000
    for message in reversed(messages):
        at = message.get('sent_at') or message.get('at')
        try:
            when = datetime.fromtimestamp(at, ZONE).strftime('%Y-%m-%d %H:%M:%S（北京时间）')
        except (TypeError, ValueError, OverflowError, OSError):
            when = ''
        mid = str(message.get('message_id') or '').strip()
        recalled = ' [已撤回]' if message.get('recalled') else ''
        id_suffix = f' #{mid}' if mid else ''
        heading = ('[' + when + '] ' if when else '') + sender_display(message) + id_suffix + recalled
        body = message_text(message).strip() or '[无文字正文]'
        record = fields([(heading, body)])
        if len(record) > remaining:
            if not rows:
                rows.append(record[:remaining - 1] + '…')
            rows.append('较早或过长的消息已省略。')
            break
        rows.append(record)
        remaining -= len(record) + 2
    return '\n\n'.join(reversed(rows)) or '无消息'

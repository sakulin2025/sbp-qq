import json
from pathlib import Path

from pydantic import ValidationError
from sakubot import speech as sakubot_speech
from sakubot.plugin import Plugin, ToolDisplay, object_schema, text

from .config import Settings
from .external_reply import ExternalReplies
from .faces import CATEGORIES as FACE_CATEGORIES, lookup_faces, resolve_face_id
from .main_sources import MainSources
from .messages import Messages
from .notices import NOTICE_META, NOTICE_SPECS, POLICY_MODES
from .onebot import OneBot
from .prompt_templates import MAIN_DEFAULT, OLD_DEFAULT, SUMMARY_DEFAULT, VARIABLES
from .protocol import (
    ACTIONS as PROTOCOL_ACTIONS,
    CATEGORIES as API_CATEGORIES,
    READ_ACTIONS,
    RESTRICTED_SUGGESTIONS,
    TARGETS as PROTOCOL_TARGETS,
    catalog_query,
)
from .receiver import Receiver


_SEND_REDIRECT = frozenset({"send_msg", "send_private_msg", "send_group_msg"})
_FORWARD_REDIRECT = frozenset({"send_forward_msg", "send_group_forward_msg", "send_private_forward_msg"})


def _notice_trigger_schema():
    return {
        "type": "object",
        "properties": {
            "post_type": {"type": "string"},
            "kind": {"type": "string"},
            "session_id": {"type": "string"},
            "group_id": {"type": "string"},
            "user_id": {"type": "string"},
            "description": {"type": "string"},
            "flag": {"type": "string"},
            "details": {"type": "object"},
        },
    }


class Extension(MainSources, ExternalReplies, Plugin):
    name = "qq"

    def availability(self):
        settings = self.settings
        return {"available": self.client.online.is_set(), "reason": self.client.error if settings.connection_ws else "未配置连接"}

    def setup(self):
        import asyncio

        self.config_lock = asyncio.Lock()
        self.runtime.store.db.executescript("""
        CREATE TABLE IF NOT EXISTS people (
          id TEXT PRIMARY KEY, data TEXT NOT NULL, updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS processed_messages (
          id INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, at REAL NOT NULL, session_id TEXT NOT NULL, data TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS processed_messages_session ON processed_messages(session_id,id);
        """)
        self.runtime.store.execute("UPDATE people SET data=json_remove(data,'$.is_owner') WHERE json_type(data,'$.is_owner') IS NOT NULL")
        self.config_path = self.data_dir / 'config.json'
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        legacy_path = self.runtime.config.root / 'plugin_data' / 'legacy_message_processing.json'
        if legacy_path.exists():
            legacy = json.loads(legacy_path.read_text(encoding='utf-8'))
            saved = json.loads(self.config_path.read_text(encoding='utf-8')) if self.config_path.exists() else {}
            if isinstance(legacy, dict) and isinstance(saved, dict):
                for key in ('image_model_id', 'speech_recognition'):
                    if key in legacy and key not in saved:
                        saved[key] = legacy[key]
                self.runtime.config.atomic(self.config_path, json.dumps(saved, ensure_ascii=False, indent=2) + '\n')
                legacy_path.unlink()
        saved = json.loads(self.config_path.read_text()) if self.config_path.exists() else {}
        if 'external_prompt' not in saved:
            old = self.runtime.store.kv_get('qq:external_reply', {}).get('requirements', {})
            prompt = old.get('prompt', MAIN_DEFAULT)
            saved['external_prompt'] = MAIN_DEFAULT if prompt == OLD_DEFAULT else prompt
            saved['external_prompt_mode'] = old.get('mode', 'temporary')
            self.runtime.config.atomic(self.config_path, json.dumps(saved, ensure_ascii=False, indent=2) + '\n')
        self.settings = Settings.model_validate(saved)
        if 'main_sessions' not in saved:
            self.runtime.config.atomic(self.config_path, self.settings.model_dump_json(indent=2) + '\n')
        self.declared_main_targets = set()
        self.messages = Messages(self)
        self.receiver = Receiver(self)
        self.client = OneBot(self)

        self.page(
            'manage', 'QQ', Path(__file__).parent / 'web' / 'dist', icon='connection', order=15,
            aliases=('/qq', '/connection', '/people', '/extensions/qq/connection', '/extensions/qq/people', '/extensions/external_reply/manage'),
            group_id='conversation',
        )
        self.api('config', self.get_config)
        self.api('config', self.save_config, methods=('POST',))
        self.api('prompt-defaults', self.prompt_defaults)
        self.api('status', self.status)
        self.api('diagnostics', self.diagnostics)
        self.api('diagnostics', self.refresh_diagnostics_api, methods=('POST',))
        self.api('notices', self.notices_api)
        self.api('notice-policies', self.save_notice_policies, methods=('POST',))
        self.api('image-models', self.image_models)
        self.api('asr-models', self.asr_models)
        self.api('people', self.people_records)

        self.delivery_adapter('message', self.deliver, accepts=self.accepts_target, timeout=None)
        self.migrate_reply_conflicts()
        self.setup_replies()
        self.sync_main_sources()
        self._register_triggers()
        self._register_skills()

    def _register_triggers(self):
        filter_params = object_schema({
            "session_id": text("可选，仅匹配指定会话（Group:群号 或 Private:QQ号）"),
            "group_id": text("可选，仅匹配指定群号"),
            "user_id": text("可选，仅匹配指定用户 QQ 号"),
        })

        def match_event(event, params):
            if not isinstance(params, dict):
                return True
            if params.get("session_id") and str(event.get("session_id", "")).lower() != str(params["session_id"]).strip().lower():
                return False
            if params.get("group_id") and str(event.get("group_id", "")) != str(params["group_id"]).strip():
                return False
            if params.get("user_id") and str(event.get("user_id", "")) != str(params["user_id"]).strip():
                return False
            return True

        self.trigger_source(
            "notice.*", "QQ 平台通知", filter_params, _notice_trigger_schema(),
            id_description="通知事件族，例如 qq.notice.notify.poke、qq.notice.message_recall、qq.notice.group_increase",
            match=match_event,
        )
        self.trigger_source(
            "request.*", "QQ 好友/群申请", filter_params, _notice_trigger_schema(),
            id_description="申请事件族，例如 qq.request.friend、qq.request.group.add、qq.request.group.invite",
            match=match_event,
        )

    def _register_skills(self):
        self.skill_handler(
            'people_lookup',
            '通过 QQ ID 或昵称检索曾见过的人，返回稳定 ID、昵称和群名片。同名需区分 ID。',
            object_schema({'query': text('QQ ID、昵称或历史群名片的检索词；同名必须按稳定 QQ ID 区分')}, ('query',)),
            self.people_lookup,
            skill='messaging',
            tool_exposure='deferred',
            display=ToolDisplay(label='检索 QQ 人物', icon='people'),
        )
        self.skill_handler(
            'qq_send',
            '向指定 QQ 私聊或群聊发消息。支持纯文本、结构化 segments、引用回复(reply_to)、@成员(at)、内置表情(face_id/face_name)及群临时私聊(group_id)。默认本轮来源会话；主人的固定私聊可填 owner。',
            {
                'type': 'object',
                'properties': {
                    'target': text('owner、main、private:QQ号、group:群号；留空使用本轮来源，main 使用当前 QQ 主会话源'),
                    'text': text('要发送的文字'),
                    'reply_to': {'anyOf': [{'type': 'string'}, {'type': 'integer'}], 'description': '可选，要引用回复的目标消息 ID'},
                    'at': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 20, 'description': '可选，群聊要 @ 的 QQ 号列表，支持 "all"'},
                    'face_id': {'anyOf': [{'type': 'string'}, {'type': 'integer'}], 'description': '可选，要附带的 QQ 系统表情 ID（可用 qq_face_lookup 查询）'},
                    'face_name': text('可选，要附带的 QQ 系统表情名称（如 微笑、doge），自动解析为表情 ID'),
                    'group_id': {'anyOf': [{'type': 'string'}, {'type': 'integer'}], 'description': '可选，仅向非好友群成员发起临时私聊时填写来源群号'},
                    'segments': {
                        'type': 'array',
                        'maxItems': 30,
                        'description': 'OneBot 消息段数组；每项包含 type 和 data，例如 text/image/at/face/reply/dice/rps/poke',
                        'items': {
                            'type': 'object',
                            'properties': {
                                'type': text('消息段类型，例如 text/image/at/face/reply/dice/rps/poke'),
                                'data': {'type': 'object', 'additionalProperties': True, 'description': '按段类型定义的数据'},
                            },
                            'required': ['type', 'data'],
                            'additionalProperties': True,
                        },
                    },
                },
                'required': [],
                'additionalProperties': False,
            },
            self.send,
            skill='messaging',
            tool_exposure='deferred',
            display=ToolDisplay(
                label='发送 QQ 消息',
                matched=lambda args, _: f"发送 QQ 消息 → {args.get('target') or '当前会话'}",
                icon='send',
            ),
        )
        self.skill_handler(
            'qq_send_voice',
            '将文字用框架音色合成为 QQ 语音并发送。target 与 qq_send 相同；省略音色使用当前主音色，可用 speech_voices 查询音色条目 ID。只发送语音，不额外发送正文；成功后不要重复发送同一内容。',
            object_schema({
                'text': {**text('要朗读并发送的正文'), 'minLength': 1, 'maxLength': 4000},
                'voice_id': text('可选框架音色条目 ID，省略使用当前主音色'),
                'target': text('owner、main、private:QQ号、group:群号；省略与 qq_send 相同，使用本轮来源'),
            }, ('text',)),
            self.send_voice,
            skill='messaging',
            tool_exposure='deferred',
            display=ToolDisplay(label='发送 QQ 语音', icon='send'),
        )
        self.skill_handler(
            'qq_send_forward',
            '向指定 QQ 群聊或私聊发送合并转发消息。每个节点可引用已有消息 ID（id），或自定义正文/消息段（text/segments，可选 user_id 与 nickname）。',
            {
                'type': 'object',
                'properties': {
                    'target': text('owner、main、private:QQ号、group:群号；留空使用本轮来源'),
                    'nodes': {
                        'type': 'array',
                        'minItems': 1,
                        'maxItems': 50,
                        'description': '合并转发节点列表，每项提供 id 或 text/segments',
                        'items': {
                            'type': 'object',
                            'properties': {
                                'id': {'anyOf': [{'type': 'string'}, {'type': 'integer'}], 'description': '引用已有消息 ID'},
                                'user_id': {'anyOf': [{'type': 'string'}, {'type': 'integer'}], 'description': '自定义节点发送者 QQ 号，默认机器人自身'},
                                'nickname': text('自定义节点显示昵称，默认机器人昵称'),
                                'text': text('自定义节点文字正文'),
                                'segments': {
                                    'type': 'array',
                                    'maxItems': 20,
                                    'items': {
                                        'type': 'object',
                                        'properties': {'type': text('段类型'), 'data': {'type': 'object', 'additionalProperties': True}},
                                        'required': ['type', 'data'],
                                        'additionalProperties': True,
                                    },
                                },
                            },
                            'additionalProperties': False,
                        },
                    },
                },
                'required': ['nodes'],
                'additionalProperties': False,
            },
            self.send_forward,
            skill='messaging',
            tool_exposure='deferred',
            display=ToolDisplay(label='发送 QQ 合并转发', icon='send'),
        )
        self.skill_handler(
            'qq_forward_get',
            '按需读取并递归展开 QQ 合并转发消息的正文内容，带深度、节点数与字符上限保护。',
            object_schema({
                'res_id': {**text('合并转发资源 ID（来自入站合并转发消息的 res_id）'), 'minLength': 1, 'maxLength': 512},
                'max_depth': {'type': 'integer', 'minimum': 1, 'maximum': 5, 'description': '最大嵌套展开深度，默认 3'},
                'max_nodes': {'type': 'integer', 'minimum': 1, 'maximum': 100, 'description': '最多读取节点总数，默认 40'},
                'max_chars': {'type': 'integer', 'minimum': 500, 'maximum': 30000, 'description': '最大返回字符预算，默认 12000'},
            }, ('res_id',)),
            self.forward_get,
            skill='messaging',
            tool_exposure='deferred',
            display=ToolDisplay(label='读取 QQ 合并转发', icon='chat'),
        )
        self.skill_handler(
            'qq_face_lookup',
            '检索 QQ 内置系统表情目录（329 个官方表情），支持按名称、编号、分类分页查询，用于发送准确表情或添加表情回应。',
            object_schema({
                'query': text('可选，表情名称或编号关键词，留空列出目录'),
                'category': {'type': 'string', 'enum': list(FACE_CATEGORIES), 'description': '表情分类：all/normal/super/random/chain，默认 all'},
                'offset': {'type': 'integer', 'minimum': 0, 'description': '分页偏移，默认 0'},
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100, 'description': '每页返回条数，默认 30'},
            }),
            self.face_lookup,
            skill='messaging',
            tool_exposure='deferred',
            display=ToolDisplay(label='查询 QQ 表情目录', icon='search'),
        )
        self.skill_handler(
            'qq_read',
            '查询当前 OneBot 协议端的只读 QQ 资料（状态、好友、群信息、成员、历史消息、群精华、群公告、群/私聊文件、媒体与 OCR、群申请列表）。按真实 ID 识别人，不凭昵称授权；参数见 qq_api。',
            {
                'type': 'object',
                'properties': {
                    'action': {'type': 'string', 'enum': list(READ_ACTIONS), 'description': '只读 OneBot 动作名称'},
                    'params': {'type': 'object', 'additionalProperties': True, 'description': '所选 OneBot 动作参数对象，按 qq_api 查询填写'},
                },
                'required': ['action'],
                'additionalProperties': False,
            },
            self.read,
            skill='messaging',
            tool_exposure='deferred',
            display=ToolDisplay(
                label='查询 QQ 资料',
                matched=lambda args, _: f"查询 QQ：{args.get('action', '')}",
                icon='search',
            ),
        )
        self.skill_handler(
            'qq_action',
            '操作 Agent 自己的 QQ 账号（戳一戳、点赞、撤回、表情回应、群管理、文件管理、申请审批等），自动适配 NapCat 与 SnowLuma 差异。action/params 可先用 qq_api 查询；普通发送用 qq_send，合并转发用 qq_send_forward；结果未知不自动重试。',
            {
                'type': 'object',
                'properties': {
                    'action': text('OneBot action 名称，例如 group_poke、friend_poke、send_like、delete_msg、set_msg_emoji_like、set_group_ban'),
                    'params': {'type': 'object', 'additionalProperties': True, 'description': '动作参数对象，不包含认证令牌'},
                },
                'required': ['action'],
                'additionalProperties': False,
            },
            self.action,
            skill='messaging',
            tool_exposure='deferred',
            display=ToolDisplay(
                label='执行 QQ 账号操作',
                matched=lambda args, _: f"执行 QQ 操作：{args.get('action', '')}",
                icon='connection',
            ),
        )
        self.skill_handler(
            'qq_recent',
            '按需查询本地归档的 QQ 消息与会话内平台事件，可指定群聊或私聊并按 before 游标翻页。归档内容不会自动加入主上下文。',
            object_schema({
                'target': text('可选 owner、main、private:QQ号 或 group:群号；留空使用本轮来源'),
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100, 'description': '最多返回条数，默认 30'},
                'before': {'type': 'integer', 'minimum': 1, 'description': '可选，分页游标（上一页最早消息的本地 id）'},
            }),
            self.recent,
            skill='messaging',
            tool_exposure='deferred',
            display=ToolDisplay(label='查询 QQ 归档消息', icon='chat'),
        )
        self.skill_handler(
            'qq_notices',
            '按需查询归档的 QQ 平台通知和好友/加群申请，可按类型筛选并获取处理申请所需的 flag。不会自动加入主上下文。',
            object_schema({
                'before': {'type': 'integer', 'minimum': 1, 'description': '上一页 next_before 的本地通知 ID，首次省略'},
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 100, 'description': '最多返回的通知条数，默认 30'},
                'kind': text('可选筛选：notice、request，或具体事件标识如 notify/poke、message_recall、request/friend'),
            }),
            self.notices,
            skill='messaging',
            tool_exposure='deferred',
            display=ToolDisplay(label='查询 QQ 通知与申请', icon='bell'),
        )
        self.skill_handler(
            'qq_api',
            '按需查询当前协议端（NapCat/SnowLuma）的实测版本、兼容性状态、内置 70+ OneBot 动作目录、参数说明及端差异提示。',
            object_schema({
                'category': {'type': 'string', 'enum': list(API_CATEGORIES), 'description': '按分类筛选动作目录，默认 all'},
                'action': text('可选，查询单个动作的精确参数与协议端差异说明'),
            }),
            self.api_documentation,
            skill='messaging',
            tool_exposure='deferred',
            display=ToolDisplay(label='查询 QQ 接口目录', icon='file'),
        )

    async def start(self):
        self.isolate_archives()
        # Retire work queued by the removed built-in group routing feature.
        self.runtime.store.execute("UPDATE events SET status='recorded' WHERE source='qq' AND status='routing'")
        self.background(self.receiver.run())
        self.connection_job = None
        if self.settings.connection_ws:
            self.connection_job = self.background(self.client.run())

    async def stop(self):
        await self.messages.stop()
        await super().stop()

    def isolate_archives(self):
        # Retain historical audit rows while removing accidental main-context entries.
        changed = self.runtime.store.execute("""UPDATE events
            SET meta=json_set(meta,'$.exclude_context',json('true'),'$.exclude_main',json('true'))
            WHERE (source='qq-notice'
              OR (source='qq' AND json_extract(meta,'$.exclude_main')=1)
              OR (source='agent' AND json_extract(meta,'$.delivery') IS NOT NULL AND json_extract(meta,'$.conversation_source') IS NULL AND target!=?))
              AND (coalesce(json_extract(meta,'$.exclude_context'),0)=0
                OR coalesce(json_extract(meta,'$.exclude_main'),0)=0)""",
            ('private:' + self.settings.owner_id,)).rowcount
        if changed:
            boundary = self.runtime.chat.boundary()
            self.runtime.store.kv_set('agent:main-summary', {'cutoff': boundary['cutoff'], 'text': ''})
            self.runtime.store.log('info', self.id, 'context.archives.isolated', data={'records': changed})

    @staticmethod
    def accepts_target(target):
        try:
            OneBot.target_params(target)
            return True
        except ValueError:
            return False

    async def deliver(self, packet):
        return await self.send_part(packet['target'], packet)

    async def status(self, request):
        return {
            'online': self.client.online.is_set(),
            'backend': self.settings.backend,
            'self_id': self.client.self_id,
            'nickname': self.client.nickname,
            'error': self.client.error,
            'retry_at': self.client.retry_at,
            'version_info': self.client.version_info,
            'runtime_status': self.client.runtime_status,
            'compatibility': self.client.compatibility(),
        }

    async def diagnostics(self, request):
        notice_count = self.runtime.store.one(
            "SELECT COUNT(*) AS total FROM logs WHERE source='qq' AND event='notification.archived'"
        )["total"]
        disabled = set(self.settings.disabled_actions)
        total_actions = len(PROTOCOL_ACTIONS)
        enabled_actions = sum(1 for name in PROTOCOL_ACTIONS if name not in disabled)
        return {
            'status': await self.status(request),
            'targets': PROTOCOL_TARGETS,
            'actions': {
                'total': total_actions,
                'enabled': enabled_actions,
                'disabled': list(self.settings.disabled_actions),
                'restricted_suggestions': [{'action': k, 'label': v} for k, v in RESTRICTED_SUGGESTIONS],
            },
            'notice_specs': [NOTICE_META[spec[0]] for spec in NOTICE_SPECS],
            'notice_policies': dict(self.settings.notice_policies),
            'policy_modes': list(POLICY_MODES),
            'request_notify_main': self.settings.request_notify_main,
            'archived_notices_count': notice_count,
        }

    async def refresh_diagnostics_api(self, request):
        await self.client.refresh_diagnostics()
        return await self.diagnostics(request)

    async def notices_api(self, request):
        params = request.query_params
        before = int(params['before']) if params.get('before', '').isdigit() else None
        limit = max(1, min(100, int(params['limit']))) if params.get('limit', '').isdigit() else 30
        kind = params.get('kind', '').strip()
        return self._query_notices(before=before, limit=limit, kind=kind)

    async def save_notice_policies(self, request):
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError('配置格式不正确')
        patch = {}
        if 'notice_policies' in data:
            patch['notice_policies'] = data['notice_policies']
        if 'request_notify_main' in data:
            if type(data['request_notify_main']) is not bool:
                raise ValueError('request_notify_main 必须为布尔值')
            patch['request_notify_main'] = data['request_notify_main']
        if not patch:
            raise ValueError('缺少要更新的字段')
        async with self.config_lock:
            merged = {**self.settings.model_dump(), **patch}
            try:
                updated = Settings.model_validate(merged)
            except ValidationError as exc:
                reason = exc.errors(include_input=False)[0]['msg'].removeprefix('Value error, ')
                raise ValueError('配置无效：' + reason) from None
            self.runtime.config.atomic(self.config_path, updated.model_dump_json(indent=2) + '\n')
            self.settings = updated
        return {
            'notice_policies': dict(self.settings.notice_policies),
            'request_notify_main': self.settings.request_notify_main,
        }

    async def image_models(self, request):
        settings = self.runtime.config.settings
        return [
            {'id': model.id, 'name': model.name or model.model_id}
            for model in settings.models
            if model.enabled and model.capabilities.text and model.capabilities.image
            and any(provider.id == model.provider_id and provider.enabled for provider in settings.providers)
        ]

    async def asr_models(self, request):
        models = sakubot_speech.available_models(self.runtime, None, 'asr')
        return [{'id': model.id, 'name': model.name or model.model_id} for _, model in models]

    async def get_config(self, request):
        values = self.settings.model_dump()
        for name in ('napcat_token', 'snowluma_token'):
            values[name + '_configured'] = bool(values.pop(name))
        values['restricted_suggestions'] = [{'action': k, 'label': v} for k, v in RESTRICTED_SUGGESTIONS]
        return values

    async def prompt_defaults(self, request):
        return {'main': MAIN_DEFAULT, 'summary': SUMMARY_DEFAULT, 'variables': list(VARIABLES)}

    async def save_config(self, request):
        import asyncio

        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError('配置格式不正确')
        data = dict(data)
        data.pop('restricted_suggestions', None)
        for name in (
            'external_prompt', 'external_prompt_mode', 'notice_policies',
            'request_notify_main', 'disabled_actions', 'asr_model_id',
            'semanticize_components', 'component_spoof_protection', 'expose_message_id',
        ):
            data.setdefault(name, getattr(self.settings, name))
        for name in ('napcat_token', 'snowluma_token'):
            if not data.get(name):
                data[name] = getattr(self.settings, name)
        try:
            settings = Settings.model_validate(data)
        except ValidationError as exc:
            reason = exc.errors(include_input=False)[0]['msg'].removeprefix('Value error, ')
            raise ValueError('配置无效：' + reason) from None
        if settings.image_model_id and settings.image_model_id != self.settings.image_model_id:
            _, model = self.runtime.config.settings.selected_model(model_id=settings.image_model_id)
            if not model or not model.capabilities.image:
                raise ValueError('请选择支持图片的已启用模型')
        if settings.asr_model_id and settings.asr_model_id != self.settings.asr_model_id:
            available_asr = {model.id for _, model in sakubot_speech.available_models(self.runtime, None, 'asr')}
            if settings.asr_model_id not in available_asr:
                raise ValueError('请选择已启用的语音识别（ASR）模型')
        # Reconfigure only this connection; do not reload the plugin or framework.
        async with self.config_lock:
            self.reject_reply_conflicts(settings)
            self.runtime.config.atomic(self.config_path, settings.model_dump_json(indent=2) + '\n')
            reconnect = any(getattr(settings, key) != getattr(self.settings, key) for key in ('backend', 'connection_ws', 'connection_token'))
            if reconnect and self.connection_job:
                self.connection_job.cancel()
                await asyncio.gather(self.connection_job, return_exceptions=True)
                if self.connection_job in self.jobs:
                    self.jobs.remove(self.connection_job)
            self.settings = settings
            self.sync_main_sources()
            if reconnect:
                self.connection_job = None
                if settings.connection_ws:
                    self.connection_job = self.background(self.client.run())
            self.client.changed()
        return await self.get_config(request)

    async def main_response(self, packet, *, target):
        return await self.send_part(target, packet)

    async def main_tool_event(self, packet, *, target):
        event = packet.get('event')
        if event not in ('tool.started', 'compression.started', 'compression.completed', 'compression.failed'):
            return
        message = ('🔨函数调用：' + str(packet.get('name', ''))) if event == 'tool.started' else {
            'compression.started': '🗜️ 正在压缩上下文',
            'compression.completed': '🗜️ 上下文压缩完成',
            'compression.failed': '⚠️ 上下文压缩失败',
        }[event]
        identifier = 'qq:tool:' + str(packet['run_id']) + ':' + str(packet.get('call_id') or packet.get('compression_id')) + ':' + event + ':' + target
        params = {**OneBot.target_params(target), 'message': [{'type': 'text', 'data': {'text': message}}]}
        async with self.client.target_lock(target):
            return await self.client.action('send_msg', params, identifier, target, message)

    async def send_part(self, target, packet):
        from sakubot.artifacts import media_url

        packet = {**packet, 'url': media_url(packet.get('url', ''))}
        kind = packet['type']
        if kind == 'text':
            return await self.client.send(target, packet['text'], packet['delivery_id'] + ':qq')
        if kind == 'file':
            params = OneBot.target_params(target)
            action = 'upload_group_file' if 'group_id' in params else 'upload_private_file'
            async with self.client.target_lock(target):
                return await self.client.action(
                    action,
                    {**params, 'file': packet['url'], 'name': packet.get('name') or 'file'},
                    packet['delivery_id'] + ':qq',
                    target,
                )
        segment = {'type': 'record' if kind == 'audio' else kind, 'data': {'file': packet['url']}}
        return await self.client.send(target, '', packet['delivery_id'] + ':qq', [segment])

    async def people_lookup(self, inv, args):
        query = args['query'].casefold()
        return [row['data'] for row in self.runtime.store.list_records('people') if query in str(row['data']).casefold()][:50]

    async def people_records(self, request):
        return self.runtime.store.list_records("people")

    def send_target(self, inv, supplied=None):
        target = supplied or inv.target
        if target == 'owner':
            target = self.client.owner_target()
        elif target == 'main':
            target = self.default_main_target(inv if not supplied else None)
        return target

    async def send_voice(self, inv, args):
        import asyncio
        from sakubot.artifacts import media_url
        from sakubot.speech import publish_audio

        target = self.send_target(inv, args.get('target'))
        OneBot.target_params(target)
        if not self.client.online.is_set():
            raise ValueError('QQ 未连接，未进行语音合成')
        rendered = await self.synthesize_speech(inv, args['text'], voice_id=args.get('voice_id', ''))
        artifact = await asyncio.to_thread(publish_audio, self, rendered['audio'], 'speech.' + rendered['format'])
        result = await self.send(inv, {
            'target': target,
            'text': args['text'],
            'segments': [{'type': 'record', 'data': {'file': media_url(artifact['url'])}}],
        })
        return {'target': target, 'voice_id': rendered['voice_id'], 'result': result}

    def _build_send_segments(self, target: str, args: dict):
        content = args.get('text', '')
        segments = list(args.get('segments') or [])
        reply_to = args.get('reply_to')
        at_list = args.get('at') or []
        face_id = args.get('face_id')
        face_name = args.get('face_name')

        has_convenience = any(v is not None and v != '' and v != [] for v in (reply_to, at_list, face_id, face_name))
        if not has_convenience:
            return content, segments or None

        prefix = []
        if reply_to not in (None, ''):
            rid = str(reply_to).strip()
            if not rid.lstrip('-').isdigit():
                raise ValueError('reply_to 必须为有效消息 ID')
            prefix.append({'type': 'reply', 'data': {'id': rid}})
        if at_list:
            if not target.startswith('group:'):
                raise ValueError('仅群聊支持 at 参数')
            for member in at_list:
                uid = str(member).strip()
                if uid != 'all' and not uid.isdigit():
                    raise ValueError(f'无效的 @ 目标：{uid}')
                prefix.append({'type': 'at', 'data': {'qq': uid}})
        body = list(segments)
        if not body and content:
            body.append({'type': 'text', 'data': {'text': content}})
        if face_id not in (None, '') or (isinstance(face_name, str) and face_name.strip()):
            resolved_face = resolve_face_id(face_id, face_name)
            body.append({'type': 'face', 'data': {'id': resolved_face}})
        combined = prefix + body
        return content, combined

    async def send(self, inv, args):
        target = self.send_target(inv, args.get('target'))
        extra_params = {}
        if args.get('group_id') not in (None, ''):
            if not target.startswith('private:'):
                raise ValueError('group_id 仅用于向群成员发起私聊临时会话')
            gid = str(args['group_id']).strip()
            if not gid.isdigit() or int(gid) <= 0:
                raise ValueError('group_id 必须为有效群号')
            extra_params['group_id'] = int(gid)
        content, segments = self._build_send_segments(target, args)
        if not content.strip() and not segments:
            raise ValueError("消息不能为空")
        result = await self.client.send(target, content, inv.run_id + ":" + inv.call_id, segments, extra_params=extra_params)
        source = self.id + '.' + self.source_identifier(target)
        if target in self.declared_main_targets:
            inv.metadata.setdefault('sent_source_texts', {}).setdefault(source, []).append(content)
        archived = inv.agent_id != 'main' or target not in self.declared_main_targets
        self.runtime.store.event(
            "context", "agent", content or "[消息附件]", target=target,
            meta={
                "role": "assistant",
                "run_id": inv.run_id,
                "delivery": inv.run_id + ":" + inv.call_id,
                "source_label": "QQ",
                "exclude_context": archived,
                "exclude_main": archived,
                **({"conversation_source": source} if not archived else {}),
            },
        )
        return result

    async def send_forward(self, inv, args):
        target = self.send_target(inv, args.get('target'))
        target_params = OneBot.target_params(target)
        raw_nodes = args.get('nodes') or []
        if not raw_nodes:
            raise ValueError('合并转发至少需要一个节点')
        onebot_nodes = []
        preview_lines = []
        for item in raw_nodes:
            if item.get('id') not in (None, ''):
                mid = str(item['id']).strip()
                if not mid.lstrip('-').isdigit():
                    raise ValueError(f'无效的节点消息 ID：{mid}')
                onebot_nodes.append({'type': 'node', 'data': {'id': mid}})
                preview_lines.append(f'[引用消息 #{mid}]')
                continue
            segs = list(item.get('segments') or [])
            txt = str(item.get('text') or '')
            if not segs and not txt.strip():
                raise ValueError('自定义合并转发节点必须提供 text 或 segments')
            node_content = segs or [{'type': 'text', 'data': {'text': txt}}]
            uid = str(item.get('user_id') or self.client.self_id or '10000').strip()
            if not uid.isdigit():
                raise ValueError(f'无效的节点发送者 QQ 号：{uid}')
            nick = str(item.get('nickname') or self.client.nickname or 'QQ用户')[:60]
            onebot_nodes.append({'type': 'node', 'data': {'user_id': uid, 'nickname': nick, 'content': node_content}})
            preview_lines.append(f'{nick}：{txt or "[消息附件]"}')
        action = 'send_group_forward_msg' if 'group_id' in target_params else 'send_private_forward_msg'
        summary = '[合并转发] ' + ' / '.join(preview_lines[:3]) + (f' 等 {len(preview_lines)} 条' if len(preview_lines) > 3 else '')
        async with self.client.target_lock(target):
            result = await self.client.action(
                action,
                {**target_params, 'messages': onebot_nodes},
                inv.run_id + ':' + inv.call_id,
                target,
                summary,
            )
        source = self.id + '.' + self.source_identifier(target)
        archived = inv.agent_id != 'main' or target not in self.declared_main_targets
        self.runtime.store.event(
            'context', 'agent', summary, target=target,
            meta={
                'role': 'assistant',
                'run_id': inv.run_id,
                'delivery': inv.run_id + ':' + inv.call_id,
                'source_label': 'QQ',
                'exclude_context': archived,
                'exclude_main': archived,
                **({'conversation_source': source} if not archived else {}),
            },
        )
        return result

    async def forward_get(self, inv, args):
        return await self.messages.read_forward(
            args['res_id'],
            max_depth=args.get('max_depth', 3),
            max_nodes=args.get('max_nodes', 40),
            max_chars=args.get('max_chars', 12000),
        )

    async def face_lookup(self, inv, args):
        return lookup_faces(
            query=args.get('query', ''),
            category=args.get('category', 'all'),
            offset=args.get('offset', 0),
            limit=args.get('limit', 30),
        )

    async def read(self, inv, args):
        return await self.client.call(args['action'], args.get('params', {}))

    async def action(self, inv, args):
        action = args['action']
        if action in READ_ACTIONS:
            return await self.read(inv, args)
        if action in _SEND_REDIRECT:
            raise ValueError("发送消息请使用 qq_send，以便记录目的地和避免重复回复")
        if action in _FORWARD_REDIRECT:
            raise ValueError("发送合并转发消息请使用 qq_send_forward")
        return await self.client.action(action, args.get('params', {}), inv.run_id + ':' + inv.call_id)

    async def recent(self, inv, args):
        target = args.get('target') or inv.target
        if target == 'owner':
            target = self.client.owner_target()
        elif target == 'main':
            target = self.default_main_target(inv if not args.get('target') else None)
        return self.messages.list(target, args.get('limit', 30), before=args.get('before'))

    def _query_notices(self, *, before=None, limit=30, kind=''):
        cursor = before or 9223372036854775807
        fetch_limit = limit * 4 if kind else limit
        rows = self.runtime.store.rows(
            """SELECT id,at,data FROM logs WHERE source='qq'
            AND event='notification.archived' AND id<? ORDER BY id DESC LIMIT ?""",
            (cursor, min(400, fetch_limit)),
        )
        items = []
        last_scanned = None
        for row in rows:
            last_scanned = row['id']
            parsed = json.loads(row['data'])
            if kind:
                post_type = parsed.get('post_type', '')
                event_kind = parsed.get('kind', '')
                if kind in ('notice', 'request'):
                    if post_type != kind:
                        continue
                elif event_kind != kind and parsed.get('notice_type') != kind and parsed.get('request_type') != kind:
                    continue
            items.append({**row, 'data': parsed})
            if len(items) >= limit:
                break
        next_cursor = items[-1]['id'] if len(items) >= limit else (last_scanned if kind and len(rows) == min(400, fetch_limit) else (items[-1]['id'] if items else None))
        return {'items': items, 'next_before': next_cursor}

    async def notices(self, inv, args):
        return self._query_notices(
            before=args.get('before'),
            limit=args.get('limit', 30),
            kind=str(args.get('kind') or '').strip(),
        )

    async def api_documentation(self, inv, args):
        return catalog_query(
            self.settings.backend,
            category=args.get('category', 'all'),
            action=str(args.get('action') or '').strip(),
            disabled_actions=self.settings.disabled_actions,
            version_info=self.client.version_info,
        )

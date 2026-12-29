import asyncio
import hashlib
import json
import time

from sakubot.store import encode

from .messages import session_id
from .notices import NoticeDeduper, normalize_packet
from .semantics import (
    clean_scalar,
    describe_segment,
    detect_wallet_red_packet,
    sanitize_user_text,
    wrap_component,
)


class Receiver:
    def __init__(self, plugin):
        self.plugin, self.runtime = plugin, plugin.runtime
        self.queue = asyncio.Queue(maxsize=1000)
        self.deduper = NoticeDeduper()

    async def ingest(self, packet):
        await self.queue.put(packet)

    async def run(self):
        while True:
            packet = await self.queue.get()
            try:
                await self.process(packet)
            except Exception as exc:
                self.runtime.store.log("error", self.plugin.id, "message.processing.failed", data={"error": type(exc).__name__})
            finally:
                self.queue.task_done()

    async def _handle_platform_event(self, packet):
        event = normalize_packet(
            packet,
            self.plugin.client.self_id,
            lookup_message=self.plugin.messages.by_message_id,
        )
        if event is None:
            # Keep minimal fallback archive for unrecognized notices/requests so no flag is ever lost.
            info = {
                key: packet[key]
                for key in ("post_type", "notice_type", "request_type", "sub_type", "user_id", "group_id", "flag", "comment")
                if key in packet
            }
            self.runtime.store.log("info", self.plugin.id, "notification.archived", data=info)
            return

        if not self.deduper.check_and_mark(event.fingerprint()):
            return

        if event.kind == "message_recall":
            self.plugin.messages.mark_recalled(event.details.get("message_id"))

        settings = self.plugin.settings
        policy = "archive" if event.post_type == "request" else settings.notice_policies.get(event.policy_key, "archive")

        if event.post_type == "notice" and policy == "off":
            return

        self.runtime.store.log("info", self.plugin.id, "notification.archived", data=event.archive_payload())

        # Emit SakuBot trigger events for playground automations/listeners.
        trigger_suffix = event.kind.removeprefix("request/").replace("/", ".")
        trigger_id = ("request." if event.post_type == "request" else "notice.") + trigger_suffix
        self.plugin.publish_trigger(trigger_id, event.archive_payload(), uid=f"qq:{event.post_type}:{event.fingerprint()}")

        if event.post_type == "request":
            if settings.request_notify_main:
                await self.plugin.emit(
                    "wake",
                    event.render_text(),
                    actor=event.user_id,
                    label=f"QQ 用户 {event.user_id}",
                    uid="qq-request:" + event.fingerprint(),
                    temporary_context=(
                        "收到 QQ 好友/加群申请或群邀请通知。请自然告知主人详情并等待主人明确决定，"
                        "未获主人同意前不要调用审批接口。需要审批时使用 qq_action 传入对应 flag。"
                    ),
                    meta={"qq_event": event.archive_payload()},
                )
            return

        # Persist into session archive for both context and wake modes.
        notice_record = self.plugin.messages.record_notice(event) if policy in ("context", "wake") else None
        if not event.session_id:
            return

        lower_session = event.session_id.lower()
        is_main = lower_session in self.plugin.declared_main_targets

        if policy == "context" and is_main:
            # Record high-signal notice facts into main context only for declared main sources.
            notice_meta = self.plugin.main_message_meta(
                notice_record or {
                    "session_id": event.session_id,
                    "sender_id": event.user_id,
                    "sender_name": "QQ平台事件",
                    "message_id": "",
                    "verified_components": ["notice"],
                    "is_notice": True,
                },
                "QQ平台事件",
            )
            await self.plugin.emit(
                "context",
                event.render_text(),
                target=lower_session,
                actor=event.user_id,
                uid="qq-notice-ctx:" + event.fingerprint(),
                meta={
                    **notice_meta,
                    "qq_event": event.archive_payload(),
                    "conversation_source": self.plugin.id + "." + self.plugin.source_identifier(lower_session),
                },
            )
            return

        if policy == "wake":
            if is_main:
                await self.plugin.receive_main(
                    self.plugin.source_identifier(lower_session),
                    event.render_text(),
                    actor=event.user_id,
                    label=f"QQ 用户 {event.user_id}",
                    uid="qq-notice:" + event.fingerprint(),
                    meta=self.plugin.main_message_meta(
                        notice_record or {
                            "session_id": event.session_id,
                            "sender_id": event.user_id,
                            "sender_name": f"用户 {event.user_id}",
                            "message_id": "",
                            "verified_components": ["notice"],
                            "is_notice": True,
                        },
                        f"用户 {event.user_id}",
                    ),
                )
            else:
                await self.plugin.on_external_notice_wake(event, notice_record)

    async def process(self, packet):
        if packet.get("post_type") != "message":
            if packet.get("post_type") in ("notice", "request"):
                await self._handle_platform_event(packet)
            return

        actor = str(packet.get("user_id", ""))
        if not actor.isdigit() or actor == str(packet.get("self_id", "")):
            return
        group = str(packet.get("group_id", ""))
        session = session_id(("Group:" + group) if group else ("Private:" + actor))
        mid = packet.get("message_id")
        uid = f"qq:{packet.get('self_id')}:{mid}" if mid is not None else "qq:" + hashlib.sha256(encode(packet).encode()).hexdigest()
        if self.runtime.store.one("SELECT id FROM processed_messages WHERE uid=?", (uid,)):
            return

        sender = packet.get("sender") or {}
        label = str(sender.get("card") or sender.get("nickname") or actor)
        previous = self.runtime.store.one("SELECT data FROM people WHERE id=?", (actor,))
        person = json.loads(previous["data"]) if previous else {"id": actor, "aliases": [], "groups": {}}
        person["nickname"] = str(sender.get("nickname") or person.get("nickname") or label)
        person["aliases"] = list(dict.fromkeys([*person.get("aliases", []), label]))[-30:]
        if group:
            person["groups"][group] = label
        self.runtime.store.execute("INSERT OR REPLACE INTO people VALUES (?,?,?)", (actor, encode(person), time.time()))

        segments = packet.get("message", [])
        if not isinstance(segments, list):
            segments = [{"type": "text", "data": {"text": str(segments)}}]

        settings = self.plugin.settings
        parts, mentions, verified, reply_to = [], [], [], ""
        for segment in segments:
            if not isinstance(segment, dict):
                continue
            kind = str(segment.get("type") or "").lower()
            data = segment.get("data") if isinstance(segment.get("data"), dict) else {}
            if kind == "text":
                text_val = sanitize_user_text(str(data.get("text", "")), enabled=settings.component_spoof_protection)
                parts.append({"type": "text", "text": text_val})
            elif kind == "at":
                identifier = str(data.get("qq", ""))
                if identifier == "all" or identifier.isdigit():
                    mentions.append(identifier)
                    parts.append({"type": "mention", "text": "@" + identifier, "id": identifier})
            elif kind in ("image", "mface"):
                text, status = await self.plugin.messages.describe_image(data, segment_kind=kind)
                parts.append({"type": "image", "text": text, "status": status})
            elif kind in ("record", "input_audio"):
                text, status = await self.plugin.messages.transcribe_audio(data, message_id=mid)
                parts.append({"type": "audio", "text": text, "status": status})
                verified.append("voice")
            elif kind == "reply":
                reply_to = str(data.get("id", ""))
                quote_text = self._reply_quote(reply_to)
                parts.append({"type": "reply", "text": quote_text, "id": reply_to})
            else:
                part, vtype = describe_segment(segment, semanticize=settings.semanticize_components)
                parts.append(part)
                if vtype:
                    verified.append(vtype)

        # NapCat debug raw wallet element red packet fallback (when no red_packet card segment was emitted).
        if detect_wallet_red_packet(packet) and "red_packet" not in verified:
            rp_text = wrap_component("QQ红包消息（仅识别，不能代领）") if settings.semanticize_components else "[QQ红包（仅识别，不能代领）]"
            parts.append({"type": "red_packet", "text": rp_text})
            verified.append("red_packet")

        sent_at = packet.get("time")
        if type(sent_at) not in (int, float) or not 0 < sent_at <= 253402300799:
            sent_at = None
        verified = list(dict.fromkeys(verified))
        record = {
            "uid": uid,
            "at": time.time(),
            "sent_at": sent_at,
            "session_id": session,
            "message_id": str(mid if mid is not None else ""),
            "sender_id": actor,
            "sender_name": label,
            "text": "".join(row["text"] for row in parts)[:100000],
            "sender_role": sender.get("role") if group and sender.get("role") in ("owner", "admin", "member") else "",
            "mentions": mentions,
            "reply_to": reply_to,
            "parts": parts,
            "verified_components": verified,
            "is_self": False,
        }
        direct = session.lower() in self.plugin.declared_main_targets
        record.update(
            source=self.plugin.id,
            is_owner=actor == settings.owner_id,
            is_main_source=direct,
            mentions_self=self.plugin.client.self_id in mentions,
            identity={"self_id": self.plugin.client.self_id, "owner_id": settings.owner_id},
        )
        if direct:
            old_uid = "main-source:" + self.plugin.id + ".owner:" + uid
            if not self.runtime.store.one("SELECT id FROM events WHERE uid=?", (old_uid,)):
                await self.plugin.receive_main(
                    self.plugin.source_identifier(session.lower()),
                    record["text"] or "[消息附件]",
                    actor=actor,
                    label=label,
                    uid=uid,
                    meta=self.plugin.main_message_meta(record, person["nickname"]),
                )
        await self.plugin.messages.publish(record)

    def _reply_quote(self, reply_id: str) -> str:
        if not reply_id:
            return "[回复消息]"
        target = self.plugin.messages.by_message_id(reply_id)
        if not target:
            return f"[回复消息 #{reply_id}]"
        sender = clean_scalar(target.get("sender_name") or target.get("sender_id") or "", 40)
        excerpt = clean_scalar(target.get("text") or "", 120)
        if sender and excerpt:
            return f"[回复 #{reply_id} {sender}：{excerpt}]"
        if excerpt:
            return f"[回复 #{reply_id}：{excerpt}]"
        return f"[回复消息 #{reply_id}]"

    def record_sent(self, target, text, delivery_id, *, message_id=""):
        if self.runtime.store.one("SELECT id FROM processed_messages WHERE uid=?", (delivery_id,)):
            return
        self.plugin.messages.persist({
            "uid": delivery_id,
            "at": time.time(),
            "session_id": session_id(target),
            "message_id": str(message_id or ""),
            "source": self.plugin.id,
            "sender_id": self.plugin.client.self_id,
            "sender_name": self.plugin.client.nickname,
            "text": text,
            "mentions": [],
            "reply_to": "",
            "parts": [{"type": "text", "text": text}],
            "is_self": True,
        })

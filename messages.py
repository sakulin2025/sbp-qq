from __future__ import annotations

import asyncio
import base64
import copy
import io
import json
from pathlib import Path
import re
import time
import uuid

import httpx
from PIL import Image, UnidentifiedImageError
from sakubot import speech as sakubot_speech
from sakubot.image_description import describe_content
from sakubot.plugin import Invocation
from sakubot.store import encode

from .semantics import (
    classify_image_segment,
    clean_scalar,
    describe_segment,
    extract_forward_id,
    sanitize_user_text,
    wrap_component,
)


def session_id(value):
    if not isinstance(value, str):
        raise ValueError("会话 ID 无效")
    value = value.strip()
    match = re.fullmatch(r'([A-Za-z][A-Za-z0-9_.-]{0,63}):([^\s:]{1,160})', value)
    if not match:
        raise ValueError('会话 ID 应为类型:标识符')
    return match[1].capitalize() + ':' + match[2]


def _check_animated_base64(url: str) -> bool | None:
    """Detect animated frames only for already-in-memory base64 payloads without extra downloads."""
    raw_b64 = ""
    if url.startswith("base64://"):
        raw_b64 = url[9:]
    elif url.startswith("data:image/") and ";base64," in url:
        raw_b64 = url.split(";base64,", 1)[1]
    if not raw_b64:
        return None
    try:
        blob = base64.b64decode(raw_b64, validate=False)
        with Image.open(io.BytesIO(blob)) as img:
            return bool(getattr(img, "is_animated", False) or getattr(img, "n_frames", 1) > 1)
    except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError):
        return None


class Messages:
    def __init__(self, plugin):
        self.plugin = plugin
        self.runtime = plugin.runtime
        self.subscriptions = {}
        self.subscription_jobs = set()

    async def stop(self):
        for owner in {entry["owner"] for entry in self.subscriptions.values()}:
            self.remove_owner(owner)
        jobs = list(self.subscription_jobs)
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)

    def subscribe(self, owner, sessions, callback):
        if not isinstance(sessions, (list, tuple, set)):
            raise ValueError("订阅会话列表无效")
        sessions = {session_id(value) for value in sessions}
        key = uuid.uuid4().hex
        entry = {"owner": owner, "sessions": sessions, "callback": callback, "queue": asyncio.Queue(maxsize=1000)}
        self.subscriptions[key] = entry
        job = asyncio.create_task(self.deliver(key, entry), name="message-subscription:" + owner)
        entry["job"] = job
        self.subscription_jobs.add(job)
        job.add_done_callback(self.subscription_jobs.discard)
        return lambda: self.unsubscribe(key)

    def unsubscribe(self, key):
        entry = self.subscriptions.pop(key, None)
        if entry:
            entry["job"].cancel()

    def remove_owner(self, owner):
        for key, entry in list(self.subscriptions.items()):
            if entry["owner"] == owner:
                self.unsubscribe(key)

    async def deliver(self, key, entry):
        while True:
            message = await entry["queue"].get()
            try:
                if key in self.subscriptions and self.runtime.registry.loaded(entry["owner"]):
                    await entry["callback"](copy.deepcopy(message))
            except Exception as exc:
                self.runtime.store.log(
                    "error",
                    entry["owner"],
                    "message.subscription.failed",
                    data={"session_id": message["session_id"], "error": type(exc).__name__},
                )
            finally:
                entry["queue"].task_done()

    def list(self, session, limit=20, before=None):
        identifier = session_id(session)
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("消息条数应为 1~500")
        rows = self.runtime.store.rows(
            "SELECT data FROM processed_messages WHERE session_id=? AND id<? ORDER BY id DESC LIMIT ?",
            (identifier, before or 9223372036854775807, limit),
        )
        return [json.loads(row["data"]) for row in reversed(rows)]

    def by_message_id(self, identifier):
        if identifier in (None, ""):
            return None
        row = self.runtime.store.one(
            "SELECT data FROM processed_messages WHERE json_extract(data,'$.message_id')=? ORDER BY id DESC LIMIT 1",
            (str(identifier),),
        )
        return json.loads(row["data"]) if row else None

    def mark_recalled(self, message_id) -> dict | None:
        if message_id in (None, ""):
            return None
        row = self.runtime.store.one(
            "SELECT id, data FROM processed_messages WHERE json_extract(data,'$.message_id')=? ORDER BY id DESC LIMIT 1",
            (str(message_id),),
        )
        if not row:
            return None
        record = json.loads(row["data"])
        if not record.get("recalled"):
            record["recalled"] = True
            record["recalled_at"] = time.time()
            self.runtime.store.execute("UPDATE processed_messages SET data=? WHERE id=?", (encode(record), row["id"]))
        return record

    async def describe_image(self, data, *, segment_kind="image"):
        raw_url = data.get("url") or data.get("file") or ""
        raw_url = raw_url if isinstance(raw_url, str) else ""
        public_url = raw_url if raw_url.startswith(("http://", "https://")) else ""
        semanticize = self.plugin.settings.semanticize_components
        category, summary = classify_image_segment(segment_kind, data)
        animated = _check_animated_base64(raw_url) if semanticize else None

        if semanticize:
            if category == "market_face":
                tag = "QQ商城表情" + (f"：{summary}" if summary else "") + ("（动态）" if animated else "")
            elif category == "sticker":
                base = "QQ动态表情包" if animated else "QQ表情包"
                tag = f"{base}：{summary}" if summary else base
            else:
                base = "QQ动图" if animated else "图片消息"
                tag = f"{base}：{summary}" if summary else base
        else:
            tag = "图片消息"

        def format_out(description: str) -> str:
            url_part = f"(URL: {public_url})" if public_url else ""
            if semanticize and category == "market_face" and description == "未启用图片解读":
                return wrap_component(tag)
            return f"[{tag}{url_part} 图片描述：{description}]"

        model_id = self.plugin.settings.image_model_id
        _, model = self.runtime.config.settings.selected_model(model_id=model_id)
        if not model_id:
            return format_out("未启用图片解读"), "disabled"
        if not model or not model.capabilities.image:
            return format_out("图片解读模型不可用"), "unavailable"
        url = raw_url
        if url.startswith("base64://"):
            url = "data:image/jpeg;base64," + url[9:]
        if not url.startswith(("https://", "http://", "data:image/")):
            return format_out("图片无法读取"), "unavailable"
        try:
            text, usage = await describe_content(
                self.runtime,
                [{"type": "image_url", "image_url": {"url": url}}],
                source="qq",
                model_id=model_id,
                output_tokens=1024,
            )
            self.runtime.store.log("info", "qq", "image.described", data={"model_id": model_id, "usage": usage})
            return format_out(text[:12000]), "done"
        except Exception as exc:
            self.runtime.store.log("warning", "qq", "image.failed", data={"error": type(exc).__name__})
            return format_out("图片解读失败"), "failed"

    async def _download_audio_bytes(self, record_info: dict) -> tuple[bytes, str]:
        """Load audio bytes from OneBot get_record output without imposing plugin size caps."""
        b64 = record_info.get("base64")
        if isinstance(b64, str) and b64.strip():
            return base64.b64decode(b64), str(record_info.get("file_name") or "voice.wav")
        source = str(record_info.get("file") or record_info.get("url") or "").strip()
        if not source:
            raise ValueError("协议端未返回可用语音数据")
        if source.startswith("base64://"):
            return base64.b64decode(source[9:]), "voice.wav"
        if source.startswith(("http://", "https://")):
            chunks = []
            async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10), follow_redirects=True) as client:
                async with client.stream("GET", source) as response:
                    response.raise_for_status()
                    async for chunk in response.aiter_bytes():
                        chunks.append(chunk)
            return b"".join(chunks), Path(source.split("?", 1)[0]).name or "voice.wav"
        path = Path(source.removeprefix("file://"))
        if path.is_file():
            return await asyncio.to_thread(path.read_bytes), path.name
        raise ValueError("无法读取协议端返回的语音位置")

    async def _transcribe_via_model(self, data: dict) -> str:
        file_ref = str(data.get("file") or data.get("url") or "").strip()
        if not file_ref:
            return ""
        invocation = Invocation("qq:asr:" + uuid.uuid4().hex, "qq", agent_id="plugin:qq", origin="plugin")
        asr_id = self.plugin.settings.asr_model_id
        provider, model = sakubot_speech.select_model(self.runtime, invocation, "asr", asr_id)
        for fmt in ("wav", "mp3"):
            try:
                record_info = await self.plugin.client._call("get_record", {"file": file_ref, "out_format": fmt})
            except Exception:
                continue
            if not isinstance(record_info, dict):
                continue
            audio_bytes, filename = await self._download_audio_bytes(record_info)
            if not sakubot_speech.audio_format(audio_bytes):
                continue
            outcome = await sakubot_speech.run(self.runtime, invocation, provider, model, "asr", audio_bytes, filename)
            text = str(outcome.get("text") or "").strip()
            if text:
                self.runtime.store.log("info", "qq", "audio.transcribed", data={"via": "model", "model_id": model.id})
                return text
        return ""

    async def transcribe_audio(self, data, *, message_id=""):
        mode = self.plugin.settings.speech_recognition
        if mode == "off":
            return "[语音未识别]", "disabled"

        text = ""
        via = ""
        if mode in ("model", "auto"):
            try:
                text = await self._transcribe_via_model(data if isinstance(data, dict) else {})
                if text:
                    via = "model"
            except Exception as exc:
                self.runtime.store.log("warning", "qq", "audio.model_failed", data={"error": type(exc).__name__})

        if not text and mode in ("protocol", "auto") and message_id not in (None, ""):
            try:
                text = await self.plugin.client.fetch_ptt_text(message_id)
                if text:
                    via = "protocol"
                    self.runtime.store.log("info", "qq", "audio.transcribed", data={"via": "protocol"})
            except Exception as exc:
                self.runtime.store.log("warning", "qq", "audio.protocol_failed", data={"error": type(exc).__name__})

        if not text:
            return "[语音识别失败]", "failed"
        bounded = text[:6000]
        if self.plugin.settings.semanticize_components:
            return wrap_component(f"QQ语音消息：{bounded}"), f"done:{via}"
        return bounded, f"done:{via}"

    def render_segments_sync(self, segments, *, sanitize=True) -> tuple[list[dict], list[str]]:
        """Synchronous semanticization for remote history and forward nodes (no vision/ASR network calls)."""
        if not isinstance(segments, list):
            segments = [{"type": "text", "data": {"text": str(segments)}}]
        semanticize = self.plugin.settings.semanticize_components
        protect = sanitize and self.plugin.settings.component_spoof_protection
        parts, verified = [], []
        for segment in segments:
            if not isinstance(segment, dict):
                continue
            kind = str(segment.get("type") or "").lower()
            data = segment.get("data") if isinstance(segment.get("data"), dict) else {}
            if kind == "text":
                parts.append({"type": "text", "text": sanitize_user_text(str(data.get("text", "")), enabled=protect)})
            elif kind == "at":
                qq = str(data.get("qq", ""))
                if qq == "all" or qq.isdigit():
                    parts.append({"type": "mention", "text": "@" + qq, "id": qq})
            elif kind in ("image", "mface"):
                cat, summary = classify_image_segment(kind, data)
                label = {"market_face": "QQ商城表情", "sticker": "QQ表情包", "image": "QQ图片"}[cat]
                txt = wrap_component(f"{label}：{summary}" if summary else label) if semanticize else "[图片]"
                parts.append({"type": "image", "text": txt})
            elif kind in ("record", "input_audio"):
                parts.append({"type": "audio", "text": wrap_component("QQ语音消息") if semanticize else "[语音]"})
                verified.append("voice")
            elif kind == "reply":
                rid = str(data.get("id", ""))
                parts.append({"type": "reply", "text": f"[回复消息 #{rid}]" if rid else "[回复消息]", "id": rid})
            else:
                part, vtype = describe_segment(segment, semanticize=semanticize)
                parts.append(part)
                if vtype:
                    verified.append(vtype)
        return parts, list(dict.fromkeys(verified))

    def semanticize_remote_message(self, raw):
        if not isinstance(raw, dict):
            return raw
        parts, verified = self.render_segments_sync(raw.get("message", []))
        sender = raw.get("sender") if isinstance(raw.get("sender"), dict) else {}
        return {
            "message_id": str(raw.get("message_id", "")),
            "sender_id": str(raw.get("user_id", sender.get("user_id", ""))),
            "sender_name": str(sender.get("card") or sender.get("nickname") or raw.get("user_id", "")),
            "time": raw.get("time"),
            "text": "".join(p["text"] for p in parts)[:12000],
            "parts": parts,
            "verified_components": verified,
        }

    def semanticize_history_response(self, data):
        rows = data.get("messages", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        return {
            "source": "remote",
            "messages": [self.semanticize_remote_message(item) for item in rows if isinstance(item, dict)],
        }

    async def read_forward(self, res_id: str, *, max_depth: int = 3, max_nodes: int = 40, max_chars: int = 12000) -> dict:
        if not isinstance(res_id, str) or not res_id.strip():
            raise ValueError("res_id 不能为空")
        res_id = res_id.strip()
        if type(max_depth) is not int or not 1 <= max_depth <= 5:
            raise ValueError("max_depth 应在 1 到 5 之间")
        if type(max_nodes) is not int or not 1 <= max_nodes <= 100:
            raise ValueError("max_nodes 应在 1 到 100 之间")
        if type(max_chars) is not int or not 500 <= max_chars <= 30000:
            raise ValueError("max_chars 应在 500 到 30000 之间")

        visited: set[str] = set()
        state = {"nodes": 0, "chars": 0, "truncated": False}

        async def walk(fid: str, depth: int) -> list[dict]:
            if fid in visited:
                return [{"sender_name": "系统", "text": f"[循环引用合并转发 {fid}]"}]
            visited.add(fid)
            payload = await self.plugin.client.call("get_forward_msg", {"id": fid})
            raw_list = (
                payload.get("messages") or payload.get("message") or []
                if isinstance(payload, dict)
                else (payload if isinstance(payload, list) else [])
            )
            items = []
            for entry in raw_list:
                if state["nodes"] >= max_nodes or state["chars"] >= max_chars:
                    state["truncated"] = True
                    break
                if not isinstance(entry, dict):
                    continue
                node = entry.get("data") if entry.get("type") == "node" and isinstance(entry.get("data"), dict) else entry
                sender = node.get("sender") if isinstance(node.get("sender"), dict) else {}
                sender_id = str(node.get("user_id") or node.get("uin") or sender.get("user_id") or "")
                sender_name = clean_scalar(
                    node.get("nickname") or node.get("name") or sender.get("card") or sender.get("nickname") or sender_id or "未知发送者",
                    120,
                )
                content = node.get("content") if "content" in node else node.get("message", [])
                parts, verified = self.render_segments_sync(content)
                text = "".join(p["text"] for p in parts)
                remaining = max(0, max_chars - state["chars"])
                if len(text) > remaining:
                    text = text[: max(0, remaining - 1)] + "…"
                    state["truncated"] = True
                state["nodes"] += 1
                state["chars"] += len(text)
                item = {
                    "sender_id": sender_id,
                    "sender_name": sender_name,
                    "time": node.get("time"),
                    "text": text,
                }
                if verified:
                    item["verified_components"] = verified
                nested_ids = []
                if isinstance(content, list):
                    for seg in content:
                        if isinstance(seg, dict) and str(seg.get("type", "")).lower() == "forward":
                            nested = extract_forward_id(seg.get("data"))
                            if nested and nested not in nested_ids:
                                nested_ids.append(nested)
                if nested_ids and depth < max_depth and not state["truncated"]:
                    item["nested"] = [
                        {"res_id": nid, "messages": await walk(nid, depth + 1)}
                        for nid in nested_ids
                    ]
                items.append(item)
            return items

        messages = await walk(res_id, 1)
        return {
            "res_id": res_id,
            "count": len(messages),
            "total_nodes": state["nodes"],
            "truncated": state["truncated"],
            "messages": messages,
        }

    def persist(self, record):
        old = self.runtime.store.one('SELECT data FROM processed_messages WHERE uid=?', (record['uid'],))
        if old:
            return json.loads(old['data'])
        fields = {
            'uid', 'at', 'sent_at', 'session_id', 'message_id', 'sender_id', 'sender_name', 'sender_role', 'text',
            'mentions', 'reply_to', 'parts', 'is_self', 'source', 'is_owner', 'is_main_source', 'mentions_self',
            'identity', 'verified_components', 'is_notice', 'notice_kind', 'recalled', 'recalled_at',
        }
        record = copy.deepcopy({key: value for key, value in record.items() if key in fields})
        record['parts'] = [{key: part[key] for key in ('type', 'text', 'id', 'status') if key in part} for part in record.get('parts', [])]
        record['identity'] = {key: str(value) for key, value in record.get('identity', {}).items() if key in ('self_id', 'owner_id')}
        record['session_id'] = session_id(record['session_id'])
        cursor = self.runtime.store.execute(
            'INSERT INTO processed_messages(uid,at,session_id,data) VALUES (?,?,?,?)',
            (record['uid'], record['at'], record['session_id'], encode(record)),
        )
        record['id'] = cursor.lastrowid
        self.runtime.store.execute('UPDATE processed_messages SET data=? WHERE uid=?', (encode(record), record['uid']))
        return record

    def record_notice(self, event):
        if not event.session_id:
            return None
        uid = "qq-notice:" + event.fingerprint()
        return self.persist({
            "uid": uid,
            "at": time.time(),
            "sent_at": event.occurred_at,
            "session_id": event.session_id,
            "message_id": "",
            "source": self.plugin.id,
            "sender_id": event.user_id,
            "sender_name": "QQ平台事件",
            "text": event.render_text(),
            "mentions": [],
            "reply_to": "",
            "parts": [{"type": "notice", "text": event.render_text()}],
            "is_self": False,
            "is_notice": True,
            "notice_kind": event.kind,
            "verified_components": ["notice"],
            "identity": {"self_id": self.plugin.client.self_id, "owner_id": self.plugin.settings.owner_id},
        })

    async def publish(self, record):
        if self.runtime.store.one('SELECT id FROM processed_messages WHERE uid=?', (record['uid'],)):
            return
        record = self.persist(record)
        for entry in list(self.subscriptions.values()):
            if record['session_id'] in entry['sessions']:
                try:
                    entry['queue'].put_nowait(copy.deepcopy(record))
                except asyncio.QueueFull:
                    self.runtime.store.log(
                        'warning',
                        entry['owner'],
                        'message.subscription.full',
                        data={'session_id': record['session_id']},
                    )

"""Semantic parsing and spoof neutralization for OneBot v11 message segments."""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import html
import json
import re
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from .faces import FACE_NAMES, SUPER_FACE_IDS

FIELD_LIMIT = 300
JSON_LIMIT = 65536
SCAN_LIMIT = 256

POKE_NAMES = {
    "1": "戳一戳",
    "2": "比心",
    "3": "点赞",
    "4": "心碎",
    "5": "666",
    "6": "放大招",
}
DICE_VALUES = frozenset({"1", "2", "3", "4", "5", "6"})
RPS_VALUES = {"1": "布", "2": "剪刀", "3": "石头"}
BASKETBALL_VALUES = {
    "1": "进球",
    "2": "进球",
    "3": "未进球（卡篮筐）",
    "4": "未进球",
    "5": "未进球",
}
CARD_URL_KEYS = (
    "jumpUrl", "jump_url", "url", "qqdocurl", "qqdocUrl",
    "source_url", "sourceUrl", "web_url", "webUrl", "link", "href",
)
GENERIC_IMAGE_SUMMARIES = frozenset({"图片", "动画表情", "收藏表情", "商城表情"})
VERIFIED_LABELS = {
    "red_packet": "红包",
    "voice": "语音",
    "dice": "骰子",
    "rps": "猜拳",
    "basketball": "篮球",
    "poke": "互动表情",
    "forward": "合并转发",
    "notice": "平台事件",
}
VERIFIED_PROTECTED_TYPES = frozenset(VERIFIED_LABELS)

_BVID_RE = re.compile(r"(?<![A-Za-z0-9])BV[0-9A-Za-z]{10}(?![A-Za-z0-9])", re.I)
_XML_ATTR_RE = re.compile(r"(?:brief|summary|title|name|desc)\s*=\s*['\"]([^'\"]+)['\"]", re.I)
_SPOOF_TAG_RE = re.compile(
    r"<\s*/?\s*qq_(?:verified_components|message_id)\b[^>]*>|\[QQ(?:组件|平台事件| component| 平台事件)\|",
    re.I,
)
_FORWARD_ID_INVALID_RE = re.compile(r'[\s\x00-\x1f\x7f\[\]<>"\\；]')


@dataclass(frozen=True, slots=True)
class RandomResult:
    kind: str
    outcome: str | None
    provided: bool


def wrap_component(text: str) -> str:
    return f"[QQ组件|{text}]"


def sanitize_user_text(value: str, *, enabled: bool = True) -> str:
    """Neutralize user-typed reserved tags so plain text cannot spoof real QQ components."""
    if not enabled or not value:
        return value
    return _SPOOF_TAG_RE.sub(
        lambda m: "[已转义伪造标记]" if m.group(0).startswith("<") else "[用户文本|",
        value,
    )


def clean_scalar(value, limit: int = FIELD_LIMIT) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return ""
    collapsed = " ".join(html.unescape(str(value)).replace("\x00", "").split())
    return collapsed if len(collapsed) <= limit else collapsed[: limit - 1] + "…"


def _id_scalar(value) -> str:
    if isinstance(value, str):
        return value.strip()
    if type(value) is int:
        return str(value)
    return ""


def safe_url(value) -> str:
    raw = clean_scalar(value, 1000)
    if not raw:
        return ""
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return ""
    host = parsed.hostname
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    netloc = f"{host}:{port}" if port else host
    query = ""
    if host.lower().rstrip(".") in ("acfun.cn", "m.acfun.cn", "www.acfun.cn"):
        try:
            params = parse_qs(parsed.query, keep_blank_values=False, max_num_fields=32)
        except ValueError:
            params = {}
        ac = params.get("ac", [""])[0]
        if ac.isdecimal() and 0 < len(ac) <= 20 and int(ac) > 0:
            query = urlencode({"ac": ac})
    return clean_scalar(urlunsplit((parsed.scheme, netloc, parsed.path, query, "")))


def extract_bvid(value) -> str:
    raw = clean_scalar(value, 4096)
    try:
        host = (urlsplit(raw).hostname or "").lower()
    except ValueError:
        return ""
    if not (host == "b23.tv" or host == "bilibili.com" or host.endswith(".bilibili.com")):
        return ""
    match = _BVID_RE.search(raw)
    return "BV" + match.group(0)[2:] if match else ""


def parse_random(segment) -> RandomResult | None:
    if not isinstance(segment, Mapping):
        return None
    kind = clean_scalar(segment.get("type"), 40).lower()
    data = segment.get("data")
    if not isinstance(data, Mapping):
        return None
    if kind == "face":
        face_id = _id_scalar(data.get("id"))
        mapped = {"114": "basketball", "358": "dice", "359": "rps"}.get(face_id)
        if not mapped:
            return None
        raw_val = data.get("resultId")
        if mapped == "basketball":
            raw = data.get("raw")
            if isinstance(raw, Mapping):
                if _id_scalar(raw.get("faceType")) in ("1", "2"):
                    return None
                if "resultId" not in data:
                    raw_val = raw.get("resultId")
        target = mapped
    elif kind in ("dice", "rps"):
        target = kind
        raw_val = data.get("result")
    else:
        return None
    val = _id_scalar(raw_val)
    if target == "dice":
        outcome = val if val in DICE_VALUES else None
    elif target == "rps":
        outcome = RPS_VALUES.get(val)
    else:
        outcome = BASKETBALL_VALUES.get(val)
    provided = bool(val) if isinstance(raw_val, str) else raw_val is not None
    return RandomResult(target, outcome, provided)


def extract_forward_id(data) -> str:
    if not isinstance(data, Mapping):
        return ""
    for key in ("id", "resid", "res_id"):
        val = data.get(key)
        if isinstance(val, str):
            val = val.strip()
            if val and len(val) <= 512 and not _FORWARD_ID_INVALID_RE.search(val):
                return val
    return ""


def _decode_json_card(value) -> Mapping | None:
    cur = value
    for _ in range(2):
        if isinstance(cur, Mapping):
            return cur
        if not isinstance(cur, str) or len(cur) > JSON_LIMIT:
            return None
        try:
            cur = json.loads(cur)
        except ValueError:
            return None
    return cur if isinstance(cur, Mapping) else None


def _has_red_packet_marker(value) -> bool:
    payload = _decode_json_card(value)
    if payload is None:
        return False
    stack = [payload]
    seen = 0
    while stack and seen < SCAN_LIMIT:
        cur = stack.pop()
        seen += 1
        if isinstance(cur, Mapping):
            for k, v in cur.items():
                if any(tok in str(k).lower() for tok in ("redpacket", "red_packet", "redpack", "wallet")):
                    return True
                stack.append(v)
        elif isinstance(cur, Sequence) and not isinstance(cur, (str, bytes, bytearray)):
            stack.extend(cur)
        elif isinstance(cur, str):
            low = cur[:FIELD_LIMIT].lower()
            if any(tok in low for tok in ("红包", "redpacket", "red_packet", "redpack", "wallet")):
                return True
    return False


def _has_wallet_element(value) -> bool:
    if not isinstance(value, (Mapping, Sequence)) or isinstance(value, (str, bytes, bytearray)):
        return False
    stack = [value]
    seen = 0
    while stack and seen < SCAN_LIMIT:
        cur = stack.pop()
        seen += 1
        if isinstance(cur, Mapping):
            low = {str(k).lower(): v for k, v in cur.items()}
            if (
                low.get("msgtype") in (10, "10")
                or low.get("elementtype") in (9, "9")
                or low.get("subelementtype") in (16, "16")
                or low.get("busiid") in (81, "81", 2602, "2602")
                or low.get("walletelement") is not None
            ):
                return True
            stack.extend(cur.values())
        elif isinstance(cur, Sequence) and not isinstance(cur, (str, bytes, bytearray)):
            stack.extend(cur)
    return False


def detect_wallet_red_packet(packet) -> bool:
    return isinstance(packet, Mapping) and _has_wallet_element(packet.get("raw"))


def _parse_contact_card(payload: Mapping, item: Mapping) -> tuple[str, list[tuple[str, str]]] | None:
    if payload.get("app") != "com.tencent.contact.lua" or payload.get("view") != "contact":
        return None
    contact_id = clean_scalar(item.get("contact"), 40)
    card_type, link_source, verified_link = "", "", False
    jump = clean_scalar(item.get("jumpUrl"), 4096)
    if jump:
        try:
            parsed = urlsplit(jump)
            query = parse_qs(parsed.query, keep_blank_values=False, max_num_fields=32)
        except ValueError:
            parsed, query = None, {}
        if parsed and parsed.scheme == "mqqapi" and parsed.netloc == "card" and parsed.path == "/show_pslcard":
            verified_link = True
            card_type = clean_scalar(query.get("card_type", [""])[0], 20)
            link_source = clean_scalar(query.get("source", [""])[0], 40)
            link_id = clean_scalar(query.get("uin", [""])[0], 40)
            if link_id:
                contact_id = link_id
    tag = clean_scalar(item.get("tag"), 40)
    if not card_type:
        if tag == "群名片":
            card_type = "group"
        elif tag in ("QQ号", "联系人名片"):
            card_type = "person"
        elif tag == "推荐好友" and payload.get("bizsrc") == "cardshare.cardshare" and verified_link and link_source == "sharecard":
            card_type = "person"
    if card_type in ("group", "person") and contact_id.isdecimal() and 0 < len(contact_id) <= 20 and int(contact_id) > 0:
        label = "QQ群名片" if card_type == "group" else "QQ联系人名片"
        id_label = "群号" if card_type == "group" else "QQ号"
        return label, [(id_label, contact_id), ("名称", clean_scalar(item.get("nickname")))]
    return None


def _describe_card(raw_value, default_label: str) -> tuple[str, str]:
    payload = _decode_json_card(raw_value)
    if payload is None:
        return wrap_component(default_label), ("json_card" if "JSON" in default_label else "miniapp")
    red_packet = _has_red_packet_marker(payload)
    label = "QQ红包卡片（仅识别，不能代领）" if red_packet else default_label
    card_kind = "red_packet" if red_packet else ("json_card" if "JSON" in default_label else "miniapp")
    fields: list[tuple[str, object]] = [
        ("标题", payload.get("title")), ("提示", payload.get("prompt")),
        ("说明", payload.get("desc")), ("摘要", payload.get("summary")),
        ("内容", payload.get("content")), ("名称", payload.get("name")),
        *(("链接", payload.get(key)) for key in CARD_URL_KEYS),
    ]
    meta = payload.get("meta")
    if isinstance(meta, Mapping):
        for item in list(meta.values())[:8]:
            if not isinstance(item, Mapping):
                continue
            contact = _parse_contact_card(payload, item)
            if contact and not red_packet:
                label, prefix = contact
                card_kind = "contact"
                fields[0:0] = prefix
            fields.extend((
                ("标题", item.get("title")), ("说明", item.get("desc")),
                ("摘要", item.get("summary")), ("内容", item.get("content")),
                ("名称", item.get("name")), ("标签", item.get("tag")),
                *(("链接", item.get(key)) for key in CARD_URL_KEYS),
            ))
    details, seen, links, bvids = [], set(), [], []
    for key, val in fields:
        if key == "链接":
            url = safe_url(val)
            if url and url not in links:
                links.append(url)
            bvid = extract_bvid(val) if url else ""
            if bvid and bvid not in bvids:
                bvids.append(bvid)
            continue
        txt = clean_scalar(val)
        if txt and txt not in seen:
            seen.add(txt)
            if len(details) < 8:
                details.append(f"{key}：{txt}")
    if links:
        details = details[:7] + [f"链接：{links[0]}"]
    if bvids and len(details) < 8:
        details.append(f"BV号：{bvids[0]}")
    body = f"{label}：{'；'.join(details)}" if details else label
    return wrap_component(body), card_kind


def classify_image_segment(kind: str, data: Mapping) -> tuple[str, str]:
    """Return (image_category, clean_summary) where category is market_face | sticker | image."""
    summary = clean_scalar(data.get("summary")).strip("[]").removeprefix("/")
    if summary in GENERIC_IMAGE_SUMMARIES:
        summary = ""
    if kind == "mface" or any(k in data for k in ("emoji_id", "emoji_package_id", "key")):
        return "market_face", summary
    sub_type = clean_scalar(data.get("sub_type", data.get("subType")), 40)
    return ("sticker" if sub_type == "1" else "image"), summary


def describe_segment(segment: Mapping, *, semanticize: bool = True) -> tuple[dict, str]:
    """Convert non-text/at/image/record/reply OneBot segments to (part_dict, verified_type)."""
    kind = clean_scalar(segment.get("type"), 40).lower()
    data = segment.get("data") if isinstance(segment.get("data"), Mapping) else {}

    if kind == "forward":
        res_id = extract_forward_id(data)
        if res_id:
            txt = (
                wrap_component(f"QQ合并转发消息；res_id={res_id}；需要查看正文时调用 qq_forward_get")
                if semanticize
                else f"[QQ合并转发 res_id={res_id}]"
            )
            return {"type": "forward", "text": txt, "id": res_id}, "forward"
        return {"type": "forward", "text": wrap_component("QQ合并转发消息") if semanticize else "[forward]"}, "forward"

    if not semanticize:
        return {"type": "attachment", "text": "[" + (kind or "unknown")[:40] + "]"}, ""

    rand = parse_random(segment)
    if rand is not None:
        title = {"dice": "QQ骰子", "rps": "QQ猜拳", "basketball": "QQ篮球"}[rand.kind]
        if rand.outcome is not None:
            desc = f"{title}：结果 {rand.outcome}" if rand.kind == "dice" else f"{title}：{rand.outcome}"
        elif rand.provided:
            desc = f"{title}：结果未知"
        else:
            desc = title
        return {"type": rand.kind, "text": wrap_component(desc)}, rand.kind

    if kind == "face":
        raw = data.get("raw") if isinstance(data.get("raw"), Mapping) else {}
        face_id = _id_scalar(data.get("id"))
        label = clean_scalar(raw.get("faceText")).removeprefix("/") or FACE_NAMES.get(face_id, "")
        face_type = _id_scalar(raw.get("faceType"))
        is_super = (face_type == "3") if face_type in ("1", "2", "3") else (face_id in SUPER_FACE_IDS)
        prefix = "QQ超级表情" if is_super else "QQ表情"
        if not label:
            label = f"未知表情(ID {face_id})" if face_id else "未知表情"
        chain = data.get("chainCount")
        suffix = f"，连击×{chain}" if type(chain) is int and chain > 1 else ""
        return {"type": "face", "text": wrap_component(f"{prefix}：{label}{suffix}"), "id": face_id}, ""

    if kind == "poke":
        poke_type = _id_scalar(data.get("type"))
        poke_id = _id_scalar(data.get("id"))
        name = clean_scalar(data.get("name")) or POKE_NAMES.get(poke_type, "")
        if not name:
            name = f"互动(type={poke_type or '?'}, id={poke_id or '?'})"
        return {"type": "poke", "text": wrap_component(f"QQ互动表情：{name}")}, "poke"

    if kind == "video":
        return {"type": "video", "text": wrap_component("视频消息")}, ""

    if kind == "file":
        name = clean_scalar(data.get("name") or data.get("file"))
        return {"type": "file", "text": wrap_component(f"文件：{name}" if name else "文件消息")}, ""

    if kind == "onlinefile":
        is_dir = data.get("isDir") is True
        name = clean_scalar(data.get("fileName") or data.get("name"))
        head = "QQ在线文件夹" if is_dir else "QQ在线文件"
        return {"type": "online_file", "text": wrap_component(f"{head}：{name}" if name else head)}, ""

    if kind == "flashtransfer":
        return {"type": "flash_transfer", "text": wrap_component("QQ闪传文件")}, ""

    if kind == "music":
        bits = []
        for label, key in (("平台", "type"), ("标题", "title"), ("说明", "content"), ("歌曲ID", "id")):
            val = clean_scalar(data.get(key))
            if val and not (key == "type" and val == "custom"):
                bits.append(f"{label}：{val}")
        url = safe_url(data.get("url"))
        if url:
            bits.append(f"链接：{url}")
        return {"type": "music", "text": wrap_component("QQ音乐卡片：" + "；".join(bits) if bits else "QQ音乐卡片")}, ""

    if kind == "contact":
        ctype = clean_scalar(data.get("type"), 20).lower()
        cid = _id_scalar(data.get("id"))
        if ctype == "group":
            txt = f"QQ群名片：群号：{cid}" if cid else "QQ群名片"
        else:
            txt = f"QQ联系人名片：QQ号：{cid}" if cid else "QQ联系人名片"
        return {"type": "contact", "text": wrap_component(txt)}, ""

    if kind == "location":
        bits = []
        for label, key in (("标题", "title"), ("说明", "content")):
            val = clean_scalar(data.get(key))
            if val:
                bits.append(f"{label}：{val}")
        lat, lon = clean_scalar(data.get("lat"), 40), clean_scalar(data.get("lon"), 40)
        if lat and lon:
            bits.append(f"纬度 {lat}，经度 {lon}")
        return {"type": "location", "text": wrap_component("QQ位置：" + "；".join(bits) if bits else "QQ位置")}, ""

    if kind == "share":
        bits = []
        for label, key in (("标题", "title"), ("说明", "content")):
            val = clean_scalar(data.get(key))
            if val:
                bits.append(f"{label}：{val}")
        url = safe_url(data.get("url"))
        if url:
            bits.append(f"链接：{url}")
            bvid = extract_bvid(data.get("url"))
            if bvid:
                bits.append(f"BV号：{bvid}")
        return {"type": "share", "text": wrap_component("QQ链接分享：" + "；".join(bits) if bits else "QQ链接分享")}, ""

    if kind in ("json", "miniapp"):
        text, card_kind = _describe_card(data.get("data"), "QQ JSON卡片" if kind == "json" else "QQ小程序卡片")
        verified = "red_packet" if card_kind == "red_packet" else ""
        return {"type": card_kind, "text": text}, verified

    if kind == "xml":
        xml_raw = data.get("data")
        if isinstance(xml_raw, str) and len(xml_raw) <= JSON_LIMIT:
            is_rp = "红包" in xml_raw
            snippets = []
            for match in _XML_ATTR_RE.finditer(xml_raw):
                val = clean_scalar(match.group(1), 160)
                if val and val not in snippets:
                    snippets.append(val)
                if len(snippets) >= 4:
                    break
            head = "QQ红包卡片（仅识别，不能代领）" if is_rp else "QQ XML卡片"
            txt = wrap_component(f"{head}：{'；'.join(snippets)}" if snippets else head)
            return {"type": "red_packet" if is_rp else "xml_card", "text": txt}, ("red_packet" if is_rp else "")
        return {"type": "xml_card", "text": wrap_component("QQ XML卡片")}, ""

    return {"type": "attachment", "text": "[" + (kind or "unknown")[:40] + "]"}, ""


def verified_display(types: Sequence[str]) -> str:
    labels = [VERIFIED_LABELS[t] for t in dict.fromkeys(types) if t in VERIFIED_LABELS]
    return "、".join(labels)

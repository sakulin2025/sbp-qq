"""OneBot v11 protocol catalog, compatibility guidance, and NapCat/SnowLuma adaptation."""
import re

TARGETS = {
    "napcat": {"min": "4.18.19", "recommended": "4.18.41", "docs": "https://napneko.github.io/api/"},
    "snowluma": {"min": "1.14.22", "recommended": "2.2.1", "docs": "https://snowluma.github.io/zh/docs/api"},
}

ACTION_NAME_RE = re.compile(r"^[._a-zA-Z0-9]{1,80}$")

# Sensitive credential-exposing or process-terminating actions blocked from model execution.
BLOCKED_ACTIONS = frozenset({
    "get_cookies",
    "get_credentials",
    "get_csrf_token",
    "get_clientkey",
    "get_rkey",
    "get_rkey_server",
    "nc_get_rkey",
    "send_packet",
    "bot_exit",
    "set_restart",
    "clean_cache",
})

# High-risk write actions surfaced in management UI for quick explicit disabling.
RESTRICTED_SUGGESTIONS: tuple[tuple[str, str], ...] = (
    ("set_group_leave", "退出群聊"),
    ("delete_friend", "删除好友"),
    ("set_group_kick", "踢出群成员"),
    ("set_group_ban", "禁言群成员"),
    ("set_group_whole_ban", "全员禁言"),
    ("set_group_admin", "设置/取消群管理员"),
    ("set_group_name", "修改群名称"),
    ("set_group_portrait", "修改群头像"),
    ("delete_group_file", "删除群文件"),
    ("delete_group_folder", "删除群文件夹"),
    ("_del_group_notice", "删除群公告"),
    ("set_friend_add_request", "处理好友申请"),
    ("set_group_add_request", "处理加群申请/邀请"),
    ("set_qq_profile", "修改机器人资料"),
    ("set_qq_avatar", "修改机器人头像"),
)

# Concise action registry: name -> {category, mode (read|write), desc, params, snowluma_note?}
ACTIONS: dict[str, dict] = {
    # status
    "get_login_info": {"category": "status", "mode": "read", "desc": "获取当前登录 QQ 号与昵称", "params": {}},
    "get_status": {"category": "status", "mode": "read", "desc": "获取协议端运行与在线状态", "params": {}},
    "get_version_info": {"category": "status", "mode": "read", "desc": "获取协议端实现与版本号", "params": {}},
    "get_online_clients": {"category": "status", "mode": "read", "desc": "获取当前账号在线客户端列表", "params": {"no_cache": "可选 bool"}},
    # account
    "set_qq_profile": {"category": "account", "mode": "write", "desc": "修改机器人昵称/个签等资料", "params": {"nickname": "可选 str", "personal_note": "可选 str"}, "snowluma_note": "SnowLuma 不支持 company/email/college 字段"},
    "set_qq_avatar": {"category": "account", "mode": "write", "desc": "修改机器人头像", "params": {"file": "必填 图片 URL/路径/base64"}},
    "set_online_status": {"category": "account", "mode": "write", "desc": "设置在线状态", "params": {"status": "必填 int", "ext_status": "可选 int", "battery_status": "可选 int"}},
    # friend
    "get_stranger_info": {"category": "friend", "mode": "read", "desc": "查询用户公开资料", "params": {"user_id": "必填 int", "no_cache": "可选 bool"}},
    "get_friend_list": {"category": "friend", "mode": "read", "desc": "获取好友列表", "params": {"no_cache": "可选 bool"}, "snowluma_note": "SnowLuma 忽略 no_cache"},
    "get_unidirectional_friend_list": {"category": "friend", "mode": "read", "desc": "获取单向好友列表", "params": {}},
    "get_recent_contact": {"category": "friend", "mode": "read", "desc": "获取最近联系人列表", "params": {"count": "可选 int"}, "snowluma_note": "SnowLuma 当前为占位空数组"},
    "send_like": {"category": "friend", "mode": "write", "desc": "给用户资料卡点赞", "params": {"user_id": "必填 int", "times": "可选 int(1-10)"}},
    "friend_poke": {"category": "friend", "mode": "write", "desc": "私聊戳一戳好友", "params": {"user_id": "必填 int"}},
    "set_friend_remark": {"category": "friend", "mode": "write", "desc": "修改好友备注", "params": {"user_id": "必填 int", "remark": "必填 str"}},
    "delete_friend": {"category": "friend", "mode": "write", "desc": "删除好友", "params": {"user_id": "必填 int"}},
    # group
    "get_group_list": {"category": "group", "mode": "read", "desc": "获取已加入的群列表", "params": {"no_cache": "可选 bool"}},
    "get_group_info": {"category": "group", "mode": "read", "desc": "获取群基本信息", "params": {"group_id": "必填 int", "no_cache": "可选 bool"}},
    "get_group_info_ex": {"category": "group", "mode": "read", "desc": "获取群扩展信息", "params": {"group_id": "必填 int"}, "snowluma_note": "SnowLuma 返回与 get_group_info 相同基础结构"},
    "get_group_honor_info": {"category": "group", "mode": "read", "desc": "获取群荣誉信息", "params": {"group_id": "必填 int", "type": "必填 all/talkative/performer/legend/strong_newbie/emotion"}},
    "get_group_at_all_remain": {"category": "group", "mode": "read", "desc": "获取 @全体成员 剩余次数", "params": {"group_id": "必填 int"}},
    "get_group_shut_list": {"category": "group", "mode": "read", "desc": "获取群禁言成员列表", "params": {"group_id": "必填 int"}, "snowluma_note": "SnowLuma 基于成员缓存派生，可能有约 60 秒延迟"},
    "get_group_member_list": {"category": "group", "mode": "read", "desc": "获取群成员列表", "params": {"group_id": "必填 int", "no_cache": "可选 bool"}},
    "get_group_member_info": {"category": "group", "mode": "read", "desc": "获取群成员详细资料", "params": {"group_id": "必填 int", "user_id": "必填 int", "no_cache": "可选 bool"}},
    "group_poke": {"category": "group", "mode": "write", "desc": "群聊戳一戳成员", "params": {"group_id": "必填 int", "user_id": "必填 int"}},
    "set_group_card": {"category": "group", "mode": "write", "desc": "修改群名片（空串清除）", "params": {"group_id": "必填 int", "user_id": "必填 int", "card": "必填 str"}},
    "set_group_special_title": {"category": "group", "mode": "write", "desc": "设置群专属头衔（需群主权限）", "params": {"group_id": "必填 int", "user_id": "必填 int", "special_title": "必填 str"}, "snowluma_note": "SnowLuma 不支持 duration 参数"},
    "set_group_ban": {"category": "group", "mode": "write", "desc": "禁言或解禁群成员（duration=0 解禁）", "params": {"group_id": "必填 int", "user_id": "必填 int", "duration": "必填 int(秒)"}},
    "set_group_whole_ban": {"category": "group", "mode": "write", "desc": "开启或关闭全员禁言", "params": {"group_id": "必填 int", "enable": "必填 bool"}},
    "set_group_kick": {"category": "group", "mode": "write", "desc": "踢出群成员", "params": {"group_id": "必填 int", "user_id": "必填 int", "reject_add_request": "可选 bool"}},
    "set_group_admin": {"category": "group", "mode": "write", "desc": "设置或取消群管理员", "params": {"group_id": "必填 int", "user_id": "必填 int", "enable": "必填 bool"}},
    "set_group_name": {"category": "group", "mode": "write", "desc": "修改群名称", "params": {"group_id": "必填 int", "group_name": "必填 str"}},
    "set_group_portrait": {"category": "group", "mode": "write", "desc": "修改群头像", "params": {"group_id": "必填 int", "file": "必填 图片 URL/路径/base64"}},
    "set_group_sign": {"category": "group", "mode": "write", "desc": "群打卡签到", "params": {"group_id": "必填 int"}},
    "set_group_leave": {"category": "group", "mode": "write", "desc": "退出群聊", "params": {"group_id": "必填 int", "is_dismiss": "可选 bool(仅 NapCat 群主解散)"}, "snowluma_note": "SnowLuma 不支持 is_dismiss=true 解散群"},
    "get_essence_msg_list": {"category": "group", "mode": "read", "desc": "获取群精华消息列表", "params": {"group_id": "必填 int"}},
    "set_essence_msg": {"category": "group", "mode": "write", "desc": "设为群精华消息", "params": {"message_id": "必填 int"}},
    "delete_essence_msg": {"category": "group", "mode": "write", "desc": "移出群精华消息", "params": {"message_id": "必填 int"}},
    "_get_group_notice": {"category": "group", "mode": "read", "desc": "获取群公告列表", "params": {"group_id": "必填 int"}},
    "_send_group_notice": {"category": "group", "mode": "write", "desc": "发布群公告", "params": {"group_id": "必填 int", "content": "必填 str", "image": "可选 图片路径/URL"}},
    "_del_group_notice": {"category": "group", "mode": "write", "desc": "删除群公告", "params": {"group_id": "必填 int", "notice_id": "必填 str"}},
    # message
    "get_msg": {"category": "message", "mode": "read", "desc": "按 message_id 获取单条消息（优先协议端并语义化，失败回退本地归档）", "params": {"message_id": "必填 int/str"}},
    "get_group_msg_history": {"category": "message", "mode": "read", "desc": "获取群历史消息（支持 source=remote|local，默认 local）", "params": {"group_id": "必填 int", "count": "可选 int(默认20)", "message_seq": "可选 int(NapCat锚点)", "message_id": "可选 int(SnowLuma锚点)", "source": "可选 local|remote"}},
    "get_friend_msg_history": {"category": "message", "mode": "read", "desc": "获取私聊历史消息（支持 source=remote|local，默认 local）", "params": {"user_id": "必填 int", "count": "可选 int(默认20)", "message_seq": "可选 int(NapCat锚点)", "message_id": "可选 int(SnowLuma锚点)", "source": "可选 local|remote"}},
    "delete_msg": {"category": "message", "mode": "write", "desc": "撤回消息", "params": {"message_id": "必填 int"}},
    "mark_msg_as_read": {"category": "message", "mode": "write", "desc": "标记消息已读", "params": {"message_id": "必填 int"}},
    "set_msg_emoji_like": {"category": "message", "mode": "write", "desc": "添加或移除消息表情回应", "params": {"message_id": "必填 int", "emoji_id": "必填 str/int(可用 qq_face_lookup 查询)", "set": "可选 bool(默认 true 添加，false 移除)"}},
    # media
    "get_image": {"category": "media", "mode": "read", "desc": "获取图片文件/下载信息", "params": {"file": "必填 str"}},
    "get_record": {"category": "media", "mode": "read", "desc": "获取语音文件或转换格式", "params": {"file": "必填 str", "out_format": "可选 wav/mp3/amr/silk"}},
    "ocr_image": {"category": "media", "mode": "read", "desc": "识别图片中的文字", "params": {"image": "必填 图片 URL 或缓存 file_id"}, "snowluma_note": "SnowLuma 仅支持 HTTP(S) URL 或缓存 file_id，不支持本地路径/base64"},
    # file
    "get_group_file_system_info": {"category": "file", "mode": "read", "desc": "获取群文件系统容量与文件数", "params": {"group_id": "必填 int"}},
    "get_group_root_files": {"category": "file", "mode": "read", "desc": "获取群根目录文件与文件夹列表", "params": {"group_id": "必填 int"}},
    "get_group_files_by_folder": {"category": "file", "mode": "read", "desc": "获取群指定文件夹内容", "params": {"group_id": "必填 int", "folder_id": "必填 str"}},
    "get_group_file_url": {"category": "file", "mode": "read", "desc": "获取群文件下载链接", "params": {"group_id": "必填 int", "file_id": "必填 str", "busid": "可选 int"}},
    "get_private_file_url": {"category": "file", "mode": "read", "desc": "获取私聊文件下载链接", "params": {"file_id": "必填 str", "user_id": "可选 int", "file_hash": "可选 str(SnowLuma)"}},
    "upload_group_file": {"category": "file", "mode": "write", "desc": "上传文件到群", "params": {"group_id": "必填 int", "file": "必填 URL/路径", "name": "必填 str", "folder": "可选 str"}},
    "upload_private_file": {"category": "file", "mode": "write", "desc": "上传文件给私聊好友", "params": {"user_id": "必填 int", "file": "必填 URL/路径", "name": "必填 str"}},
    "create_group_file_folder": {"category": "file", "mode": "write", "desc": "创建群文件夹", "params": {"group_id": "必填 int", "name": "必填 str"}},
    "delete_group_file": {"category": "file", "mode": "write", "desc": "删除群文件", "params": {"group_id": "必填 int", "file_id": "必填 str"}},
    "delete_group_folder": {"category": "file", "mode": "write", "desc": "删除群文件夹", "params": {"group_id": "必填 int", "folder_id": "必填 str"}},
    "move_group_file": {"category": "file", "mode": "write", "desc": "移动群文件（自动适配 NapCat 与 SnowLuma 目录参数名）", "params": {"group_id": "必填 int", "file_id": "必填 str", "current_parent_directory": "必填 str(兼容 parent_directory)", "target_parent_directory": "必填 str(兼容 target_directory)"}},
    "rename_group_file": {"category": "file", "mode": "write", "desc": "重命名群文件", "params": {"group_id": "必填 int", "file_id": "必填 str", "current_parent_directory": "必填 str", "new_name": "必填 str"}},
    "trans_group_file": {"category": "file", "mode": "write", "desc": "转存/传输群文件", "params": {"group_id": "必填 int", "file_id": "必填 str"}},
    # request
    "get_group_system_msg": {"category": "request", "mode": "read", "desc": "获取待处理的入群申请与群邀请", "params": {"group_id": "可选 int(SnowLuma支持)"}},
    "get_group_ignored_notifies": {"category": "request", "mode": "read", "desc": "获取被忽略/过滤的群系统通知", "params": {}},
    "set_friend_add_request": {"category": "request", "mode": "write", "desc": "同意或拒绝好友申请", "params": {"flag": "必填 str(来自 qq_notices)", "approve": "必填 bool", "remark": "可选 str(仅 NapCat)"}, "snowluma_note": "SnowLuma 忽略 remark，如需备注请在通过后调用 set_friend_remark"},
    "set_group_add_request": {"category": "request", "mode": "write", "desc": "同意或拒绝入群申请或群邀请", "params": {"flag": "必填 str(来自 qq_notices)", "sub_type": "必填 add/invite", "approve": "必填 bool", "reason": "可选 str(拒绝理由)"}},
}

CATEGORIES = ("all", "status", "account", "friend", "group", "message", "media", "file", "request")
READ_ACTIONS: tuple[str, ...] = tuple(name for name, spec in ACTIONS.items() if spec["mode"] == "read")


def parse_semver(value: str) -> tuple[int, int, int] | None:
    if not isinstance(value, str):
        return None
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", value.strip())
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def check_compatibility(backend: str, version_info: dict | None) -> dict:
    target = TARGETS.get(backend, TARGETS["napcat"])
    info = version_info if isinstance(version_info, dict) else {}
    app_name = str(info.get("app_name") or "")
    app_version = str(info.get("app_version") or "")
    protocol_version = str(info.get("protocol_version") or "")
    parsed = parse_semver(app_version)
    minimum = parse_semver(target["min"])
    status = "unknown"
    warning = ""
    if parsed and minimum:
        if parsed >= minimum:
            status = "compatible"
        else:
            status = "outdated"
            warning = f"当前版本 {app_version} 低于推荐基线 {target['min']}，部分扩展接口可能不可用"
    if app_name:
        low = app_name.lower()
        if backend == "napcat" and "snowluma" in low:
            warning = "检测到协议端为 SnowLuma，与当前所选 NapCat 配置不一致"
        elif backend == "snowluma" and "napcat" in low:
            warning = "检测到协议端为 NapCat，与当前所选 SnowLuma 配置不一致"
    return {
        "status": status,
        "target_min": target["min"],
        "recommended": target["recommended"],
        "app_name": app_name,
        "app_version": app_version,
        "protocol_version": protocol_version,
        "warning": warning,
    }


def validate_action_name(action: str) -> str:
    if not isinstance(action, str) or not ACTION_NAME_RE.fullmatch(action):
        raise ValueError("OneBot action 名称无效")
    if action in BLOCKED_ACTIONS:
        raise ValueError(f"出于安全策略，已禁止调用 {action}")
    return action


def adapt_action(backend: str, action: str, params: dict | None) -> tuple[str, dict]:
    """Normalize NapCat/SnowLuma parameter differences without hiding real errors."""
    action = validate_action_name(action)
    cleaned = dict(params or {})

    if action == "move_group_file":
        src = cleaned.pop("current_parent_directory", cleaned.pop("parent_directory", None))
        dst = cleaned.pop("target_parent_directory", cleaned.pop("target_directory", None))
        if backend == "snowluma":
            if src is not None:
                cleaned["parent_directory"] = src
            if dst is not None:
                cleaned["target_directory"] = dst
        else:
            if src is not None:
                cleaned["current_parent_directory"] = src
            if dst is not None:
                cleaned["target_parent_directory"] = dst

    elif action == "set_msg_emoji_like":
        if "emoji_id" in cleaned and cleaned["emoji_id"] is not None:
            cleaned["emoji_id"] = str(cleaned["emoji_id"]).strip()
        cleaned.setdefault("set", True)

    elif action == "set_group_leave" and backend == "snowluma":
        if cleaned.get("is_dismiss") is True:
            raise ValueError("SnowLuma 不支持通过 is_dismiss=true 解散群聊")
        cleaned.pop("is_dismiss", None)

    elif action == "ocr_image" and backend == "snowluma":
        image = str(cleaned.get("image") or "").strip()
        if image.startswith(("base64://", "file://", "/", "\\")) or re.match(r"^[A-Za-z]:\\", image):
            raise ValueError("SnowLuma 的 ocr_image 仅支持 HTTP(S) 图片 URL 或缓存 file_id，不支持本地路径或 base64")

    elif action == "set_friend_add_request" and backend == "snowluma":
        cleaned.pop("remark", None)

    return action, cleaned


def catalog_query(backend: str, category: str = "all", action: str = "", disabled_actions=(), version_info=None) -> dict:
    if category not in CATEGORIES:
        raise ValueError("category 仅支持：" + "、".join(CATEGORIES))
    disabled = set(disabled_actions or ())
    target = TARGETS.get(backend, TARGETS["napcat"])
    if action:
        spec = ACTIONS.get(action)
        if not spec:
            return {
                "backend": backend,
                "docs": target["docs"],
                "compatibility": check_compatibility(backend, version_info),
                "action": action,
                "known": False,
                "blocked": action in BLOCKED_ACTIONS,
                "disabled": action in disabled,
                "hint": "该动作未在内置目录中列出；如协议端支持且未被禁用，仍可通过 qq_action 调用。",
            }
        entry = {
            "action": action,
            "known": True,
            "disabled": action in disabled,
            **{k: v for k, v in spec.items() if k != "snowluma_note"},
        }
        if backend == "snowluma" and "snowluma_note" in spec:
            entry["backend_note"] = spec["snowluma_note"]
        return {
            "backend": backend,
            "docs": target["docs"],
            "compatibility": check_compatibility(backend, version_info),
            "entry": entry,
        }
    items = []
    for name, spec in ACTIONS.items():
        if category != "all" and spec["category"] != category:
            continue
        row = {
            "action": name,
            "category": spec["category"],
            "mode": spec["mode"],
            "desc": spec["desc"],
            "params": spec["params"],
            "disabled": name in disabled,
        }
        if backend == "snowluma" and "snowluma_note" in spec:
            row["backend_note"] = spec["snowluma_note"]
        items.append(row)
    return {
        "backend": backend,
        "docs": target["docs"],
        "compatibility": check_compatibility(backend, version_info),
        "categories": list(CATEGORIES),
        "read_actions": list(READ_ACTIONS),
        "disabled_actions": sorted(disabled),
        "total": len(items),
        "actions": items,
    }

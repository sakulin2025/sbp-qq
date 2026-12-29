"""QQ built-in system face catalog and lookup helpers."""
from dataclasses import dataclass
import unicodedata

CATEGORIES = ("all", "normal", "super", "random", "chain")

# (id, name, category, hidden) derived from QQ NT / NapCat sysface definitions.
_RAW_FACES: tuple[tuple[str, str, str, bool], ...] = (
    ("0", "惊讶", "normal", False), ("1", "撇嘴", "normal", False), ("2", "色", "normal", False),
    ("3", "发呆", "normal", False), ("4", "得意", "normal", False), ("5", "流泪", "super", False),
    ("6", "害羞", "normal", False), ("7", "闭嘴", "normal", False), ("8", "睡", "normal", False),
    ("9", "大哭", "normal", False), ("10", "尴尬", "normal", False), ("11", "发怒", "normal", False),
    ("12", "调皮", "normal", False), ("13", "呲牙", "normal", False), ("14", "微笑", "normal", False),
    ("15", "难过", "normal", False), ("16", "酷", "normal", False), ("18", "抓狂", "normal", False),
    ("19", "吐", "normal", False), ("20", "偷笑", "normal", False), ("21", "可爱", "normal", False),
    ("22", "白眼", "normal", False), ("23", "傲慢", "normal", False), ("24", "饥饿", "normal", False),
    ("25", "困", "normal", False), ("26", "惊恐", "normal", False), ("27", "流汗", "normal", False),
    ("28", "憨笑", "normal", False), ("29", "悠闲", "normal", False), ("30", "奋斗", "normal", False),
    ("31", "咒骂", "normal", False), ("32", "疑问", "normal", False), ("33", "嘘", "normal", False),
    ("34", "晕", "normal", False), ("35", "折磨", "normal", False), ("36", "衰", "normal", False),
    ("37", "骷髅", "normal", False), ("38", "敲打", "normal", False), ("39", "再见", "normal", False),
    ("41", "发抖", "normal", False), ("42", "爱情", "normal", False), ("43", "跳跳", "normal", False),
    ("46", "猪头", "normal", False), ("49", "拥抱", "normal", False), ("53", "蛋糕", "super", False),
    ("55", "炸弹", "normal", True), ("56", "刀", "normal", False), ("59", "便便", "normal", False),
    ("60", "咖啡", "normal", False), ("63", "玫瑰", "normal", False), ("64", "凋谢", "normal", False),
    ("66", "爱心", "normal", False), ("67", "心碎", "normal", False), ("74", "太阳", "super", False),
    ("75", "月亮", "super", False), ("76", "赞", "normal", False), ("77", "踩", "normal", False),
    ("78", "握手", "normal", False), ("79", "胜利", "normal", False), ("85", "飞吻", "normal", False),
    ("86", "怄火", "normal", False), ("89", "西瓜", "normal", False), ("96", "冷汗", "normal", False),
    ("97", "擦汗", "normal", False), ("98", "抠鼻", "normal", False), ("99", "鼓掌", "normal", False),
    ("100", "糗大了", "normal", False), ("101", "坏笑", "normal", False), ("102", "左哼哼", "normal", False),
    ("103", "右哼哼", "normal", False), ("104", "哈欠", "normal", False), ("105", "鄙视", "normal", False),
    ("106", "委屈", "normal", False), ("107", "快哭了", "normal", False), ("108", "阴险", "normal", False),
    ("109", "左亲亲", "normal", False), ("110", "吓", "normal", False), ("111", "可怜", "normal", False),
    ("112", "菜刀", "normal", False), ("114", "篮球", "random", False), ("116", "示爱", "normal", False),
    ("118", "抱拳", "normal", False), ("119", "勾引", "normal", False), ("120", "拳头", "normal", False),
    ("121", "差劲", "normal", False), ("122", "爱你", "normal", True), ("123", "NO", "normal", False),
    ("124", "OK", "normal", False), ("125", "转圈", "normal", False), ("129", "挥手", "normal", False),
    ("137", "鞭炮", "super", False), ("144", "喝彩", "normal", False), ("146", "爆筋", "normal", False),
    ("147", "棒棒糖", "normal", False), ("148", "喝奶", "normal", True), ("169", "手枪", "normal", False),
    ("171", "茶", "normal", False), ("172", "眨眼睛", "normal", False), ("173", "泪奔", "normal", False),
    ("174", "无奈", "normal", False), ("175", "卖萌", "normal", False), ("176", "小纠结", "normal", False),
    ("177", "喷血", "normal", False), ("178", "斜眼笑", "normal", False), ("179", "doge", "normal", False),
    ("180", "惊喜", "normal", True), ("181", "戳一戳", "super", False), ("182", "笑哭", "normal", False),
    ("183", "我最美", "normal", False), ("185", "羊驼", "normal", False), ("187", "幽灵", "normal", False),
    ("193", "大笑", "normal", True), ("194", "不开心", "normal", True), ("198", "呃", "normal", True),
    ("200", "求求", "normal", True), ("201", "点赞", "normal", False), ("202", "无聊", "normal", True),
    ("203", "托脸", "normal", True), ("204", "吃", "normal", True), ("206", "害怕", "normal", True),
    ("210", "飙泪", "normal", True), ("211", "我不看", "normal", True), ("212", "托腮", "normal", False),
    ("214", "啵啵", "normal", True), ("215", "糊脸", "normal", True), ("216", "拍头", "normal", True),
    ("217", "扯一扯", "normal", True), ("218", "舔一舔", "normal", True), ("219", "蹭一蹭", "normal", True),
    ("221", "顶呱呱", "normal", True), ("222", "抱抱", "normal", True), ("223", "暴击", "normal", True),
    ("224", "开枪", "normal", True), ("225", "撩一撩", "normal", True), ("226", "拍桌", "normal", True),
    ("227", "拍手", "normal", True), ("229", "干杯", "normal", True), ("230", "嘲讽", "normal", True),
    ("231", "哼", "normal", True), ("232", "佛系", "normal", True), ("233", "掐一掐", "normal", True),
    ("235", "颤抖", "normal", True), ("237", "偷看", "normal", True), ("238", "扇脸", "normal", True),
    ("239", "原谅", "normal", True), ("240", "喷脸", "normal", True), ("241", "生日快乐", "normal", True),
    ("243", "甩头", "normal", True), ("244", "扔狗", "normal", True), ("262", "脑阔疼", "normal", False),
    ("263", "沧桑", "normal", False), ("264", "捂脸", "normal", False), ("265", "辣眼睛", "normal", False),
    ("266", "哦哟", "normal", False), ("267", "头秃", "normal", False), ("268", "问号脸", "normal", False),
    ("269", "暗中观察", "normal", False), ("270", "emm", "normal", False), ("271", "吃瓜", "normal", False),
    ("272", "呵呵哒", "normal", False), ("273", "我酸了", "normal", False), ("277", "汪汪", "normal", False),
    ("278", "汗", "normal", True), ("281", "无眼笑", "normal", False), ("282", "敬礼", "normal", False),
    ("283", "狂笑", "normal", False), ("284", "面无表情", "normal", False), ("285", "摸鱼", "normal", False),
    ("286", "魔鬼笑", "normal", False), ("287", "哦", "normal", False), ("288", "请", "normal", True),
    ("289", "睁眼", "normal", False), ("290", "敲开心", "normal", True), ("292", "让我康康", "normal", True),
    ("293", "摸锦鲤", "normal", False), ("294", "期待", "normal", False), ("295", "拿到红包", "normal", False),
    ("297", "拜谢", "normal", False), ("298", "元宝", "normal", False), ("299", "牛啊", "normal", False),
    ("300", "胖三斤", "normal", False), ("301", "好闪", "normal", True), ("302", "左拜年", "normal", False),
    ("303", "右拜年", "normal", False), ("305", "右亲亲", "normal", False), ("306", "牛气冲天", "normal", False),
    ("307", "喵喵", "normal", False), ("311", "打call", "super", False), ("312", "变形", "super", False),
    ("314", "仔细分析", "super", False), ("317", "菜汪", "super", False), ("318", "崇拜", "super", False),
    ("319", "比心", "super", False), ("320", "庆祝", "super", False), ("322", "拒绝", "normal", True),
    ("323", "嫌弃", "normal", False), ("324", "吃糖", "super", False), ("325", "惊吓", "super", False),
    ("326", "生气", "super", False), ("332", "举牌牌", "normal", False), ("333", "烟花", "super", False),
    ("334", "虎虎生威", "normal", False), ("336", "豹富", "normal", False), ("337", "花朵脸", "super", False),
    ("338", "我想开了", "super", False), ("339", "舔屏", "super", False), ("341", "打招呼", "super", False),
    ("342", "酸Q", "super", False), ("343", "我方了", "super", False), ("344", "大怨种", "super", False),
    ("345", "红包多多", "super", False), ("346", "你真棒棒", "super", False), ("347", "大展宏兔", "normal", False),
    ("348", "福萝卜", "normal", True), ("349", "坚强", "super", False), ("350", "贴贴", "super", False),
    ("351", "敲敲", "super", False), ("352", "咦", "normal", False), ("353", "拜托", "normal", False),
    ("354", "尊嘟假嘟", "normal", False), ("355", "耶", "normal", False), ("356", "666", "normal", False),
    ("357", "裂开", "normal", False), ("358", "骰子", "random", True), ("359", "包剪锤", "random", True),
    ("360", "亲亲", "super", True), ("361", "狗狗笑哭", "super", True), ("362", "好兄弟", "super", True),
    ("363", "狗狗可怜", "super", True), ("364", "超级赞", "super", True), ("365", "狗狗生气", "super", True),
    ("366", "芒狗", "super", True), ("367", "狗狗疑问", "super", True), ("368", "奥特笑哭", "super", True),
    ("369", "彩虹", "super", True), ("370", "祝贺", "super", True), ("371", "冒泡", "super", True),
    ("372", "气呼呼", "super", True), ("373", "忙", "super", True), ("374", "波波流泪", "super", True),
    ("375", "超级鼓掌", "super", True), ("376", "跺脚", "super", True), ("377", "嗨", "super", True),
    ("378", "企鹅笑哭", "super", True), ("379", "企鹅流泪", "super", True), ("380", "真棒", "super", True),
    ("381", "路过", "super", True), ("382", "emo", "super", True), ("383", "企鹅爱心", "super", True),
    ("384", "晚安", "super", True), ("385", "太气了", "super", True), ("386", "呜呜呜", "super", True),
    ("387", "太好笑", "super", True), ("388", "太头疼", "super", True), ("389", "太赞了", "super", True),
    ("390", "太头秃", "super", True), ("391", "太沧桑", "super", True), ("392", "龙年快乐", "chain", False),
    ("393", "新年中龙", "chain", True), ("394", "新年大龙", "chain", True), ("395", "略略略", "super", False),
    ("396", "狼狗", "super", True), ("397", "抛媚眼", "super", True), ("398", "超级ok", "super", True),
    ("399", "tui", "super", True), ("400", "快乐", "super", True), ("401", "超级转圈", "super", True),
    ("402", "别说话", "super", True), ("403", "出去玩", "super", True), ("404", "闪亮登场", "super", True),
    ("405", "好运来", "super", True), ("406", "姐是女王", "super", True), ("407", "我听听", "super", True),
    ("408", "臭美", "super", True), ("409", "送你花花", "super", True), ("410", "么么哒", "super", True),
    ("411", "一起嗨", "super", True), ("412", "开心", "super", True), ("413", "摇起来", "super", True),
    ("415", "划龙舟", "chain", False), ("416", "中龙舟", "chain", True), ("417", "大龙舟", "chain", True),
    ("419", "火车", "chain", False), ("420", "中火车", "chain", True), ("421", "大火车", "chain", True),
    ("422", "粽于等到你", "super", True), ("423", "复兴号", "super", True), ("424", "续标识", "super", False),
    ("425", "求放过", "super", False), ("426", "玩火", "super", False), ("427", "偷感", "super", False),
    ("428", "收到", "normal", False), ("429", "蛇年快乐", "chain", False), ("430", "蛇身", "chain", True),
    ("431", "蛇尾", "chain", True), ("432", "灵蛇献瑞", "super", True), ("450", "撇嘴", "normal", False),
    ("451", "色", "normal", False), ("452", "微笑", "normal", False), ("453", "发呆", "normal", False),
    ("454", "得意", "normal", False), ("455", "害羞", "normal", False), ("456", "闭嘴", "normal", False),
    ("457", "睡", "normal", False), ("458", "我吗", "normal", False), ("459", "优雅", "normal", False),
    ("460", "硬撑", "normal", False), ("461", "宕机", "normal", False), ("462", "无语", "normal", False),
    ("463", "新年快乐", "normal", False), ("464", "马上到", "normal", False), ("465", "拆红包", "normal", False),
    ("466", "羞羞哒", "normal", False), ("467", "摇花手", "normal", False), ("468", "失眠", "normal", False),
    ("469", "坚毅", "normal", False), ("470", "马到成功", "normal", False), ("472", "心动", "normal", False),
    ("474", "给你一拳", "normal", False), ("475", "干饭", "normal", False), ("476", "不是吧", "normal", False),
    ("477", "你懂的", "normal", False), ("478", "对的对的", "normal", False), ("479", "不对不对", "normal", False),
    ("480", "散味儿", "normal", False), ("481", "学习", "normal", False), ("482", "热化了", "normal", False),
    ("483", "略", "normal", False), ("484", "比爱心", "normal", False),
)


@dataclass(frozen=True, slots=True)
class FaceEntry:
    id: str
    name: str
    category: str
    hidden: bool

    @property
    def is_super(self) -> bool:
        return self.category in ("super", "random", "chain")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "is_super": self.is_super,
            "hidden": self.hidden,
        }


FACES: tuple[FaceEntry, ...] = tuple(FaceEntry(*row) for row in _RAW_FACES)
FACE_BY_ID: dict[str, FaceEntry] = {entry.id: entry for entry in FACES}
FACE_NAMES: dict[str, str] = {entry.id: entry.name for entry in FACES}
SUPER_FACE_IDS: frozenset[str] = frozenset(entry.id for entry in FACES if entry.is_super)


def _norm(value: str) -> str:
    return "".join(unicodedata.normalize("NFKC", value).casefold().split()).strip("/[]")


def face_name(face_id: str) -> str:
    return FACE_NAMES.get(str(face_id).strip(), "")


def lookup_faces(query: str = "", category: str = "all", offset: int = 0, limit: int = 30) -> dict:
    if category not in CATEGORIES:
        raise ValueError("表情分类仅支持 all、normal、super、random、chain")
    if type(offset) is not int or offset < 0:
        raise ValueError("offset 必须为非负整数")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit 必须在 1 到 100 之间")
    pool = [
        entry for entry in FACES
        if category == "all"
        or (category == "super" and entry.is_super)
        or entry.category == category
    ]
    needle = _norm(query)
    if needle:
        exact = [entry for entry in pool if entry.id == needle or _norm(entry.name) == needle]
        pool = exact or [entry for entry in pool if needle in _norm(entry.name)]
    page = pool[offset:offset + limit]
    return {
        "total": len(pool),
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(page) < len(pool),
        "items": [entry.to_dict() for entry in page],
    }


def resolve_face_id(face_id=None, face_name_value=None) -> str:
    if face_id is not None and str(face_id).strip():
        raw = str(face_id).strip()
        if not raw.isdigit():
            raise ValueError("face_id 必须为数字表情编号")
        return raw
    if not isinstance(face_name_value, str) or not face_name_value.strip():
        raise ValueError("请提供 face_id 或 face_name")
    needle = _norm(face_name_value)
    exact = [entry for entry in FACES if _norm(entry.name) == needle]
    if exact:
        visible = [entry for entry in exact if not entry.hidden]
        return (visible or exact)[0].id
    partial = [entry for entry in FACES if needle in _norm(entry.name)]
    if len(partial) == 1:
        return partial[0].id
    if partial:
        names = "、".join(f"{item.name}({item.id})" for item in partial[:6])
        raise ValueError(f"匹配到多个表情，请改用明确 face_id：{names}")
    raise ValueError(f"未找到名为「{face_name_value}」的 QQ 表情，请先调用 qq_face_lookup 查询")

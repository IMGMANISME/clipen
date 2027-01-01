"""Public musical vocabulary shared by planning, the search tool and the person's own search.

Open music libraries are searched for these words and no others. What the person writes is read here, on their
computer, for the kinds of music it names; the sentence itself goes only to the AI they chose."""

from __future__ import annotations

# tag: (how it reads to the person, other ways catalogues say it, how people say it).
# The other ways are searched too, and count as the tag when a track carries one of them.
_WORDS = {
    "travel": (("旅行", "Travel"), ("road trip", "journey"), ("旅行", "旅遊", "出遊", "遊記", "公路", "trip")),
    "cinematic": (("電影感", "Cinematic"), ("soundtrack", "film score"), ("電影", "配樂感", "大片", "movie")),
    "ambient": (("氛圍", "Ambient"), ("atmospheric", "soundscape"), ("氛圍", "氣氛", "空靈", "飄")),
    "acoustic": (("原聲樂器", "Acoustic"), ("unplugged", "acoustic guitar"), ("原聲", "木吉他", "不插電")),
    "electronic": (("電子", "Electronic"), ("electronica", "synth"), ("電子", "電音", "合成器", "edm")),
    "folk": (("民謠", "Folk"), ("indie folk", "singer songwriter"), ("民謠", "鄉村")),
    "jazz": (("爵士", "Jazz"), ("smooth jazz", "swing"), ("爵士", "搖擺")),
    "classical": (("古典", "Classical"), ("orchestra", "chamber"), ("古典", "交響", "管弦")),
    "happy": (("開心", "Happy"), ("cheerful", "joyful"), ("開心", "快樂", "歡樂", "歡快", "joy", "fun")),
    "calm": (("安靜", "Calm"), ("relaxing", "soothing"), ("安靜", "平靜", "靜", "舒緩", "quiet", "relax", "slow")),
    "peaceful": (("平和", "Peaceful"), ("serene", "gentle"), ("平和", "寧靜", "溫柔", "祥和", "soft")),
    "energetic": (("有活力", "Energetic"), ("driving", "powerful"), ("活力", "動感", "熱血", "有力", "energy")),
    "dramatic": (("有張力", "Dramatic"), ("epic", "tension"), ("張力", "戲劇", "磅礡", "史詩", "緊張", "壯闊", "epic")),
    "nostalgic": (("懷舊", "Nostalgic"), ("retro", "sentimental"), ("懷舊", "懷念", "復古", "回憶", "感傷")),
    "uplifting": (("溫暖向上", "Uplifting"), ("inspiring", "hopeful"), ("溫暖", "希望", "勵志", "感動", "warm")),
    "piano": (("鋼琴", "Piano"), ("solo piano", "neoclassical"), ("鋼琴", "琴聲")),
    "guitar": (("吉他", "Guitar"), ("fingerstyle", "ukulele"), ("吉他", "烏克麗麗")),
    "strings": (("弦樂", "Strings"), ("violin", "cello"), ("弦樂", "小提琴", "大提琴")),
    "percussion": (("打擊樂", "Percussion"), ("drums", "tribal"), ("打擊", "鼓聲", "鼓點", "節奏重", "drum")),
    "chill": (("放鬆", "Chill"), ("chillout", "downtempo"), ("放鬆", "慵懶", "悠閒", "chill", "lazy")),
    "adventure": (("冒險", "Adventure"), ("exploration", "epic"), ("冒險", "探險", "登山", "戶外")),
    "nature": (("自然", "Nature"), ("organic", "forest"), ("自然", "森林", "大海", "海邊", "山林", "sea", "ocean")),
    "japanese": (("日式", "Japanese"), ("japan", "koto"), ("日式", "日本", "和風", "日系", "三味線")),
    "citypop": (("City pop", "City pop"), ("city pop", "synthpop"), ("city pop", "都會", "城市流行")),
    "bossa nova": (("Bossa nova", "Bossa nova"), ("bossa", "latin jazz"), ("bossa", "巴薩諾瓦", "巴莎諾瓦", "咖啡廳")),
    "lofi": (("Lo-fi", "Lo-fi"), ("lo-fi", "chillhop"), ("lofi", "lo-fi", "lo fi", "低傳真")),
    "kawaii": (("可愛", "Cute"), ("cute", "playful"), ("可愛", "俏皮", "萌", "cute", "playful")),
    "upbeat": (
        ("輕快", "Upbeat"),
        ("bouncy", "feel good"),
        ("輕快", "輕鬆明快", "明快", "節奏明快", "節奏感", "快節奏"),
    ),
    "funk": (("放克", "Funk"), ("funky", "groove"), ("放克", "律動", "groove")),
    "soul": (("靈魂樂", "Soul"), ("rnb", "neo soul"), ("靈魂", "r&b", "rnb", "節奏藍調")),
}

MUSIC_TAGS = list(_WORDS)
MOST_TAGS = 4


def label(tag):
    """How a tag reads to the person, in their language."""
    from clipen.i18n import tr

    return tr(*_WORDS[tag][0])


def ways_to_say(tag):
    """The tag and the other words catalogues use for it, the plainest first."""
    first = "city pop" if tag == "citypop" else tag
    return tuple(dict.fromkeys((first, *_WORDS[tag][1])))


def carries(tag, words):
    """Whether a track described by these lower-case words is that kind of music."""
    return any(way == word or f" {way} " in f" {word} " for way in (tag, *ways_to_say(tag)) for word in words)


def tags_in(text):
    """The kinds of music named in what a person wrote, in the order they named them, at most four.

    Read on this computer. A word they said they do not want (不要鋼琴, no piano) is left out."""
    import re

    lower = str(text or "").lower()
    found = {}
    for tag, (_, _, said) in _WORDS.items():
        for word in (tag, *said):
            # "relaxing" says relax and "drums" says drum, but "funk" does not say fun.
            pattern = rf"\b{re.escape(word)}(?:s|y|ing|ful|ed)?\b" if word.isascii() else re.escape(word)
            for match in re.finditer(pattern, lower):
                before = lower[max(0, match.start() - 6) : match.start()]
                if re.search(r"(不要|不想要|不用|別|不是|沒有|\bno|\bnot|without)\s*(太|很|有)?\s*$", before):
                    continue
                # A longer word at the same place says it better: 木吉他 is acoustic before it is a guitar.
                at = (match.start(), -len(word))
                if tag not in found or at < found[tag]:
                    found[tag] = at
    return sorted(found, key=found.get)[:MOST_TAGS]

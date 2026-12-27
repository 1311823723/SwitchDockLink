"""Local display names and search terms. Fingerprints always use the original catalog keys."""

from unicodedata import normalize

from .catalog import PRESETS, Preset
from .i18n import language

# Japanese and Traditional Chinese labels. Treat these as search and display
# choices, never as a request to rename a game that has already been saved.
TITLES = {
    "Fitness Boxing 3": ("フィットボクシング3", "Fitness Boxing 3"),
    "健身环大冒险": ("リングフィット アドベンチャー", "健身環大冒險"),
    "Nintendo Switch 2 秘密展": ("Nintendo Switch 2 のひみつ展", "Nintendo Switch 2 秘密展"),
    "马力欧卡丁车世界": ("マリオカート ワールド", "瑪利歐賽車世界"),
    "咚奇刚 蕉力全开": ("ドンキーコング バナンザ", "咚奇剛 蕉力全開"),
    "宝可梦 Pokopia": ("ぽこ あ ポケモン", "寶可夢 Pokopia"),
    "宝可梦传说 Z-A": ("Pokémon LEGENDS Z-A", "寶可夢傳說 Z-A"),
    "塞尔达传说 王国之泪": ("ゼルダの伝説 ティアーズ オブ ザ キングダム", "薩爾達傳說 王國之淚"),
    "塞尔达传说 旷野之息": ("ゼルダの伝説 ブレス オブ ザ ワイルド", "薩爾達傳說 曠野之息"),
    "集合啦！动物森友会": ("あつまれ どうぶつの森", "集合啦！動物森友會"),
    "超级马力欧派对 空前盛会": ("スーパー マリオパーティ ジャンボリー", "超級瑪利歐派對 空前盛會"),
    "星之卡比 探索发现": ("星のカービィ ディスカバリー", "星之卡比 探索發現"),
    "卡比的驭天飞行者": ("カービィのエアライダー", "卡比的馭天飛行者"),
    "塞尔达无双 封印战记": ("ゼルダ無双 封印戦記", "薩爾達無雙 封印戰記"),
    "密特罗德 究极4 穿越未知": ("メトロイドプライム4 ビヨンド", "密特羅德 究極4 穿越未知"),
    "马力欧网球 狂热": ("マリオテニス フィーバー", "瑪利歐網球 狂熱"),
    "耀西与不可思议的图鉴": ("ヨッシーとフカシギの図鑑", "耀西與不可思議的圖鑑"),
    "斯普拉遁 涂击队": ("スプラトゥーン レイダース", "斯普拉遁 塗擊隊"),
    "塞尔达传说 时之笛": ("ゼルダの伝説 時のオカリナ", "薩爾達傳說 時之笛"),
    "超级马力欧兄弟 惊奇": ("スーパーマリオブラザーズ ワンダー", "超級瑪利歐兄弟 驚奇"),
    "皮克敏4": ("ピクミン4", "皮克敏4"),
    "马力欧卡丁车8 豪华版": ("マリオカート8 デラックス", "瑪利歐賽車8 豪華版"),
    "超级马力欧 奥德赛": ("スーパーマリオ オデッセイ", "超級瑪利歐 奧德賽"),
    "任天堂明星大乱斗 特别版": ("大乱闘スマッシュブラザーズ SPECIAL", "任天堂明星大亂鬥 特別版"),
    "斯普拉遁3": ("スプラトゥーン3", "斯普拉遁3"),
    "宝可梦 朱": ("ポケットモンスター スカーレット", "寶可夢 朱"),
    "宝可梦 紫": ("ポケットモンスター バイオレット", "寶可夢 紫"),
    "宝可梦传说 阿尔宙斯": ("Pokémon LEGENDS アルセウス", "寶可夢傳說 阿爾宙斯"),
    "Nintendo Switch 运动": ("Nintendo Switch Sports", "Nintendo Switch 運動"),
    "路易吉洋馆3": ("ルイージマンション3", "路易吉洋樓3"),
    "超级马力欧 3D世界 ＋ 狂怒世界": (
        "スーパーマリオ 3Dワールド ＋ フューリーワールド",
        "超級瑪利歐 3D世界 ＋ 狂怒世界",
    ),
    "马力欧派对 超级巨星": ("マリオパーティ スーパースターズ", "瑪利歐派對 超級巨星"),
    "塞尔达传说 智慧的再现": ("ゼルダの伝説 知恵のかりもの", "薩爾達傳說 智慧的再現"),
    "塞尔达传说 织梦岛": ("ゼルダの伝説 夢をみる島", "薩爾達傳說 織夢島"),
    "异度神剑3": ("ゼノブレイド3", "異度神劍3"),
    "异度神剑2": ("ゼノブレイド2", "異度神劍2"),
    "火焰纹章 风花雪月": ("ファイアーエムブレム 風花雪月", "聖火降魔錄 風花雪月"),
    "朋友收集 梦想生活": ("トモダチコレクション わくわく生活", "朋友收藏集 夢想生活"),
    "赛博朋克2077 终极版": (
        "サイバーパンク2077 アルティメットエディション",
        "電馭叛客 2077 終極版",
    ),
    "双影奇境": ("スプリット・フィクション", "雙影奇境"),
    "最终幻想7 重制版 INTERGRADE": (
        "ファイナルファンタジーVII リメイク インターグレード",
        "Final Fantasy VII 重製版 INTERGRADE",
    ),
    "生化危机 安魂曲": ("バイオハザード レクイエム", "惡靈古堡 安魂曲"),
    "街头霸王6": ("ストリートファイター6", "快打旋風6"),
    "哈迪斯2": ("ハデスII", "黑帝斯 II"),
    "空洞骑士 丝之歌": ("ホロウナイト シルクソング", "空洞騎士 絲之歌"),
    "空洞骑士": ("ホロウナイト", "空洞騎士"),
    "星露谷物语": ("スターデューバレー", "星露谷物語"),
    "我的世界": ("マインクラフト", "我的世界"),
    "双人成行": ("It Takes Two", "雙人成行"),
    "胡闹厨房2": ("オーバークック2", "煮過頭！2"),
    "怪物猎人 崛起": ("モンスターハンターライズ", "魔物獵人 崛起"),
    "潜水员戴夫": ("デイヴ・ザ・ダイバー", "潛水員戴夫"),
    "堡垒之夜": ("フォートナイト", "要塞英雄"),
}

_PRESETS = {p.name: p for p in PRESETS}
_EXTRA = {
    "马力欧卡丁车世界": "マリカ マリカワールド 馬車世界 馬車9",
    "塞尔达传说 王国之泪": "ティアキン 王淚",
    "塞尔达传说 旷野之息": "ブレワイ 曠野 荒野之息",
    "集合啦！动物森友会": "あつ森 動森",
    "宝可梦传说 Z-A": "ポケモン レジェンズ ZA",
    "宝可梦传说 阿尔宙斯": "ポケモン レジェンズ アルセウス",
    "宝可梦 朱": "ポケモン朱 ポケモンSV",
    "宝可梦 紫": "ポケモン紫 ポケモンSV",
    "任天堂明星大乱斗 特别版": "スマブラ 大亂鬥",
    "斯普拉遁3": "スプラ3 噴射戰士3",
    "我的世界": "マイクラ 當個創世神",
    "双人成行": "イットテイクスツー",
    "健身环大冒险": "リングフィット 健身環",
    "胡闹厨房2": "オーバークック２ 胡鬧廚房2",
}


def variants(name: str) -> tuple[str, ...]:
    preset = _PRESETS.get(name)
    if preset is None:
        return (name,)
    return tuple(dict.fromkeys((name, preset.english, *TITLES.get(name, ()))))


def title(name: str) -> str:
    preset = _PRESETS.get(name)
    if preset is None:
        return name
    code = language()
    if code == "en":
        return preset.english
    if code in ("ja", "zh_TW"):
        japanese, traditional = TITLES.get(name, (preset.english, name))
        return japanese if code == "ja" else traditional
    return name


def search_key(text: str) -> str:
    # Match full-width Latin input and titles entered without display spaces.
    return "".join(normalize("NFKC", text).casefold().split())


def search_terms(preset: Preset) -> str:
    terms = (*variants(preset.name), *preset.aliases, *_EXTRA.get(preset.name, "").split())
    return " ".join(search_key(term) for term in terms)

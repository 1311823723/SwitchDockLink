"""Offline title lookup and build-time icon sources for SwitchDockLink.

The iconUrl references come from the public HK.zh and US.en catalogs at
https://github.com/blawar/titledb. Nintendo hosts the images. No network access
is performed here. The first URL prefers the Hong Kong listing where possible.
Regional and Switch 2 variants of the same game share a single display name.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Preset:
    name: str
    english: str
    aliases: tuple[str, ...]
    urls: tuple[str, ...]


def _game(name: str, english: str, aliases: tuple[str, ...], *icons: str) -> Preset:
    urls = tuple(f"https://img-eshop.cdn.nintendo.net/i/{icon}.jpg" for icon in icons)
    return Preset(name, english, aliases, urls)


PRESETS: tuple[Preset, ...] = (
    _game(
        "Fitness Boxing 3",
        "Fitness Boxing 3: Your Personal Trainer",
        ("有氧拳击3", "健身拳击3", "体感拳击3", "有氧拳擊3", "FB3"),
        "0328efd6127ae6cb1d2b4aece98479ed37dae6bfd45dc1fdf72f1349de36071d",
    ),
    _game(
        "健身环大冒险",
        "Ring Fit Adventure",
        ("健身环", "健身環大冒險", "RFA"),
        "639545a6797c147492117c59af403e712102781599a1561942b9db739dbcf3d9",
    ),
    _game(
        "Nintendo Switch 2 秘密展",
        "Nintendo Switch 2 Welcome Tour",
        ("秘密展", "欢迎之旅", "NS2介绍"),
        "40f397d2415cee0cdae9fc2d37972bdbf445ff931a91ba39488bba6cd7c0d8f5",
    ),
    _game(
        "马力欧卡丁车世界",
        "Mario Kart World",
        (
            "马车世界",
            "马车9",
            "马里奥赛车世界",
            "马力欧赛车世界",
            "瑪利歐賽車世界",
            "MKW",
            "MKWorld",
        ),
        "f881a2ef02b5e87cd52bdbc9713ac2b72c78dba9a6a050ba78389b846993ab2a",
    ),
    _game(
        "咚奇刚 蕉力全开",
        "Donkey Kong Bananza",
        (
            "大金刚",
            "咚奇剛",
            "蕉力全開",
            "DKB",
        ),
        "4e338d7047c3cbdac2d8c8d2c20e7b89eec166be24530b65879287d2f84d547f",
    ),
    _game(
        "宝可梦 Pokopia",
        "Pokémon Pokopia",
        (
            "宝可梦波可皮亚",
            "寶可夢",
            "百变怪",
            "Pokemon",
        ),
        "7f7dbaf5285f4508ffb69e9ab56aed3f2e435e9aefb560260f3bfbe02207e3c7",
    ),
    _game(
        "宝可梦传说 Z-A",
        "Pokémon Legends: Z-A",
        (
            "宝可梦ZA",
            "宝可梦Z-A",
            "寶可夢傳說",
            "Pokemon",
            "PLZA",
        ),
        "6767d5a5d3008e41eb03b5b352943a44df06da5fa8d30e557f13a6a17999e05b",
        "5b7ab9ae1642ca103189c3274fc4f5a7f6e44d2d9c5d306250d7f3658db3c364",
    ),
    _game(
        "塞尔达传说 王国之泪",
        "The Legend of Zelda: Tears of the Kingdom",
        (
            "王泪",
            "塞尔达王泪",
            "薩爾達傳說",
            "王國之淚",
            "TOTK",
        ),
        "54f88517e3948817f347609a3c84b2e1f0302491265fe1070ef59d06029bd1d5",
        "4b53da7ca4b118fe37c8b8040609b84dc63214d6131c51592486de9bf29ef29c",
    ),
    _game(
        "塞尔达传说 旷野之息",
        "The Legend of Zelda: Breath of the Wild",
        (
            "荒野之息",
            "塞尔达旷野",
            "薩爾達傳說",
            "曠野之息",
            "BOTW",
        ),
        "ca773f9c8f12a2f262e1e69f5aa8167370c803019d61d2df4c12311d7c376f51",
        "d3c210e61e8487200fc4c344987243a60257838187a69a6a81c42d7447d5d192",
    ),
    _game(
        "集合啦！动物森友会",
        "Animal Crossing: New Horizons",
        (
            "动森",
            "动物之森",
            "動物森友會",
            "ACNH",
        ),
        "780a8b2b6b4f59d0f7c01c5ca531a8d0c1067980ebb676795a86682e01a265f3",
        "4a320d37cd85f49d6e4a675b6d7b82f5ad13ae10b212d5b220fe4208c7d7c2f8",
    ),
    _game(
        "超级马力欧派对 空前盛会",
        "Super Mario Party Jamboree",
        (
            "超级马里奥派对",
            "马趴",
            "马派",
            "空前盛会TV",
            "超級瑪利歐派對",
            "空前盛會",
        ),
        "9068dba31f31d51abd159c546f724fadc6a521cb49fd46f0663215387121faa8",
        "404244f33a9808ec62bcb41c6a0d659fac887cb3ee376e3e42c91ab28548e06f",
    ),
    _game(
        "星之卡比 探索发现",
        "Kirby and the Forgotten Land",
        (
            "卡比探索发现",
            "星耀世界",
            "探索發現",
        ),
        "b29105539c3ee36134618d4204451ae9c525001e8068a7dcafe5a797cb1c9fae",
        "2cbe1b8750ccd744a005beabcf9d2e12a8fb9d0c69a9b06fff66dad064cf138f",
    ),
    _game(
        "卡比的驭天飞行者",
        "Kirby Air Riders",
        (
            "星之卡比",
            "卡比赛车",
            "馭天飛行者",
        ),
        "6ae9a976628a9ce1e4ca62d3c02b8ce583dc3f9b021104d260c1af4b5e0c05ee",
        "82f972cae430204d18db811f321a98630be4a7b488150008f71f1919699ee0ae",
    ),
    _game(
        "塞尔达无双 封印战记",
        "Hyrule Warriors: Age of Imprisonment",
        (
            "ZELDA无双",
            "海拉鲁无双",
            "薩爾達無雙",
            "封印戰記",
        ),
        "7aed6048928e80fcad9c636941347158ea2c7e3008eb8b1405a9d1a6461124bc",
        "c8cc7b7077f5340de35fbec612544fcc283ec91291384a79b0b73910494917ee",
    ),
    _game(
        "密特罗德 究极4 穿越未知",
        "Metroid Prime 4: Beyond",
        (
            "银河战士",
            "银河战士4",
            "密特羅德",
            "究極4",
            "MP4",
        ),
        "63656e54b4c7a1a5147755c25368071e45b8ea11410cfc4d323ad73f3b666676",
    ),
    _game(
        "马力欧网球 狂热",
        "Mario Tennis Fever",
        (
            "马里奥网球",
            "马网",
            "瑪利歐網球",
            "狂熱",
        ),
        "3cf60dc96b0c2643714f2b0355f8159c7cd35488678acd6287b295ab3ccb2bcb",
    ),
    _game(
        "耀西与不可思议的图鉴",
        "Yoshi and the Mysterious Book",
        (
            "耀西图鉴",
            "耀西與不可思議的圖鑑",
        ),
        "ea1208059bdc2726db0856edaec9c09cedaf26577be27fa8ff8d951d5f53c38b",
        "beb8c818dbd3555589424052a13447ff3a7099c42e0ef7c86182e33fc1175b65",
    ),
    _game(
        "斯普拉遁 涂击队",
        "Splatoon Raiders",
        (
            "喷射战士",
            "喷喷",
            "涂击队",
            "塗擊隊",
        ),
        "a14e2379f4f384c5303776bcf3d047f7283bf5cddb11a70da1aa043e155b7e3e",
        "3d577060fe72b932e259a20af8716740fb2a71365efa8c5904a7b40ca49a6f34",
    ),
    _game(
        "塞尔达传说 时之笛",
        "The Legend of Zelda: Ocarina of Time",
        (
            "塞尔达时之笛",
            "薩爾達傳說",
            "時之笛",
            "OOT",
        ),
        "56ce40f2da06cbcc564b345cb135bc6ead9b37ce212234060a26e5ce1adeb7dc",
        "48a2af3e9f8f0d008e0daea82272136148fb35aac5d544cc1513578cecd06765",
    ),
    _game(
        "超级马力欧兄弟 惊奇",
        "Super Mario Bros. Wonder",
        (
            "马里奥惊奇",
            "马力欧惊奇",
            "马惊",
            "同游铃铃公园",
            "超級瑪利歐兄弟",
            "驚奇",
        ),
        "bf2fca7eed5ad7ec96d03025907ea52c3efe168e02c8be96e868d8430a247a57",
    ),
    _game(
        "皮克敏4",
        "Pikmin 4",
        (
            "皮克敏",
            "皮克敏４",
            "皮克明4",
        ),
        "9e261a50bc5e3eda22373eb8eb71aadfe4edd9f8879bc42da810dccc4886d9e8",
        "06471c4bb150ff3f0a75afdaebf9891b0904ceeba003a4e888258c9cacd3c540",
    ),
    _game(
        "马力欧卡丁车8 豪华版",
        "Mario Kart 8 Deluxe",
        (
            "马车8",
            "马里奥赛车8",
            "马力欧赛车8",
            "瑪利歐賽車8",
            "豪華版",
            "MK8DX",
        ),
        "55e0720b1a064e28b5df173d30b343ecd91287dc86942f833ffbf979a7a66ec9",
    ),
    _game(
        "超级马力欧 奥德赛",
        "Super Mario Odyssey",
        (
            "马里奥奥德赛",
            "马力欧奥德赛",
            "超級瑪利歐",
            "奧德賽",
            "SMO",
        ),
        "ad4d31f664a1ce704f0219da2805f8459595bc3c01c3f04df2e32ba34a05b8c6",
    ),
    _game(
        "任天堂明星大乱斗 特别版",
        "Super Smash Bros. Ultimate",
        (
            "大乱斗",
            "任天堂明星大亂鬥",
            "特別版",
            "SSBU",
        ),
        "4e1dd77c8cb62fefcb1fa4ff440a016c7b06a9af452af90e3958aef30a18f08c",
        "08af58551a19df2a73ccb36f720388434a1965776b34675c6f69af3f93280330",
    ),
    _game(
        "斯普拉遁3",
        "Splatoon 3",
        (
            "喷射战士3",
            "喷喷3",
            "喷3",
            "漆弹大作战3",
            "斯普拉遁",
        ),
        "f8b83a587fe7235cc3fe842eaccf3d9679500a6b206e119b772f8f52572161d4",
        "1a9980faeec7c32f7e3458ad2785e46ceb0324e0325a63ac4499d7d3958abcec",
    ),
    _game(
        "宝可梦 朱",
        "Pokémon Scarlet",
        (
            "宝可梦朱",
            "宝可梦朱紫",
            "寶可夢朱",
            "Pokemon",
        ),
        "4e8e885d23225f1bc558a61a700b7b3a0af42befc61d2787966fb0ad0379d786",
        "fa0f7bba88e0bc9b24cb0a2d1707990a6bc2c59480d22b821114d1a57762fafc",
    ),
    _game(
        "宝可梦 紫",
        "Pokémon Violet",
        (
            "宝可梦紫",
            "宝可梦朱紫",
            "寶可夢紫",
            "Pokemon",
        ),
        "ce4189f48ad2e5b784053cfb27f599b2981d9333cea29328d72d24ad7f26cad1",
        "572379cee509d9dcd8ca11f8d41217d34889ea83c44aa320e22b7dd87093cedc",
    ),
    _game(
        "宝可梦传说 阿尔宙斯",
        "Pokémon Legends: Arceus",
        (
            "宝可梦阿尔宙斯",
            "宝可梦传说阿尔宙斯",
            "寶可夢傳說",
            "阿爾宙斯",
            "Pokemon",
            "PLA",
        ),
        "ea4f9be82a08c04c3ffa4f50ab4f570baa0637031c046927048bcb0445047093",
        "96acc14bf510d575c210eae08b6372fd5a536dea802da5c0331b39c4c358fe7c",
    ),
    _game(
        "Nintendo Switch 运动",
        "Nintendo Switch Sports",
        (
            "任天堂运动",
            "运动会",
            "Switch运动",
            "NS运动",
            "運動",
        ),
        "673d922befbb98a060c1244252e4df7a0c1a2cfbebf0da12103c8405894c95d2",
    ),
    _game(
        "路易吉洋馆3",
        "Luigi's Mansion 3",
        (
            "路易吉鬼屋3",
            "路易吉洋楼3",
            "路易吉洋樓３",
        ),
        "91a937093e0898302d4586a029d53a995feac41481105ee59f12578aca2826e1",
        "60601a0a7cd4f96b7b736dd4fe6da14bcefc9f1d3b649084302dcd409618f23f",
    ),
    _game(
        "超级马力欧 3D世界 ＋ 狂怒世界",
        "Super Mario 3D World + Bowser's Fury",
        (
            "马里奥3D世界",
            "马力欧3D世界",
            "超級瑪利歐",
            "狂怒世界",
        ),
        "56a5a8fee9d188547b2104c429d8118095ebdf1a977ca10179276605b187d6ee",
        "4b24fd7398f9b569642ed7846edf633456dfbf5f85ae98479eaf5c49a797c4d0",
    ),
    _game(
        "马力欧派对 超级巨星",
        "Mario Party Superstars",
        (
            "马里奥派对",
            "马趴",
            "马派",
            "瑪利歐派對",
            "超級巨星",
        ),
        "c378dfbb6c1cb6c8caba7c3eb61f49c165842f56e18085d81240a6ac023a0ffe",
        "22fa52ed91f3cb5cf8ccba24ec495035903a2534ef4020406358c716b7c4e261",
    ),
    _game(
        "塞尔达传说 智慧的再现",
        "The Legend of Zelda: Echoes of Wisdom",
        (
            "智慧再现",
            "薩爾達傳說",
            "智慧的再現",
            "EOW",
        ),
        "d69179f6aa1f95b427ab573d0f68de00ba45bcb00eee448930673493f9a2e824",
        "2dc088f59a77a690046661216ae33948dc72dfe91675cf19d7d7ac757856bfc1",
    ),
    _game(
        "塞尔达传说 织梦岛",
        "The Legend of Zelda: Link's Awakening",
        (
            "梦见岛",
            "薩爾達傳說",
            "織夢島",
        ),
        "14970422bfade3ddd8b053e7e1e593380009d6b26db7b52060f668c25ea2c22c",
        "b0b0b2d150830b70b5bb259cdabefe21d2009b55cbd58854cf6a897587249054",
    ),
    _game(
        "异度神剑3",
        "Xenoblade Chronicles 3",
        (
            "异度之刃3",
            "異度神劍3",
            "XB3",
            "XC3",
        ),
        "a91a7c99b76b081aa97f2ea64541c776c951c705a6df78328b839f673e1c1ecb",
        "be4402ec6556f50be0ec05ee9745061d69fcd970c5cc6b8aa134cbab9291c07e",
    ),
    _game(
        "异度神剑2",
        "Xenoblade Chronicles 2",
        (
            "异度之刃2",
            "異度神劍2",
            "XB2",
            "XC2",
        ),
        "3ceffd0ce7cccb1e4464798b935876981535f3cc762edcb296515aa705edb2ae",
        "0edb5a2abf375dfb0d29cf9e7c723450a93bf4d66f090dde4f3bdb68c4698ed9",
    ),
    _game(
        "火焰纹章 风花雪月",
        "Fire Emblem: Three Houses",
        (
            "火焰之纹章",
            "火纹",
            "火紋",
            "風花雪月",
            "FE3H",
        ),
        "0822a8ae6c2dbc66c82c612d469be6b1678ae1b9ab820a22587239a66ccaa21d",
        "11c6f71a52f1ac7282fe02ef9b96e0db42f7f664fc694be5bff744becd79894d",
    ),
    _game(
        "朋友收集 梦想生活",
        "Tomodachi Life: Living the Dream",
        (
            "朋友收藏",
            "夢想生活",
        ),
        "711c84928ef0da4f45eac4eb79becf1f3104799c2e299318d676e1adce825a36",
        "b5bbea3c7dbcc5932da310ed6bd1fd9c765c7daed12610f7f87d6ca17af7e7fd",
    ),
    _game(
        "赛博朋克2077 终极版",
        "Cyberpunk 2077: Ultimate Edition",
        (
            "赛博朋克",
            "2077",
            "电驭叛客",
            "電馭叛客",
            "CP2077",
        ),
        "16237db2953ba8749fe03e24693f49986a6dca1a79ca21b85bc201334053a0a2",
        "9ed62009d3ddfe6e3c020fb1273374200052bb18c1880385ae2e5966223f93fe",
    ),
    _game(
        "双影奇境",
        "Split Fiction",
        ("雙影奇境",),
        "882f1915f4cdf8d4b5823d7bf17ed91797fe1b54f7b29ade658812aa18023f4a",
        "0fbfe62302042fdb8fa9125a56c67d867bdeda55f394e369362be0606f1d9b45",
    ),
    _game(
        "最终幻想7 重制版 INTERGRADE",
        "Final Fantasy VII Remake Intergrade",
        (
            "最终幻想VII",
            "最終幻想7",
            "FF7",
            "FF7R",
        ),
        "40e2d66ad69bddb5fb5f7b1ba1c02504576bcbb3ec2adf82ef9793e184a02f2b",
    ),
    _game(
        "生化危机 安魂曲",
        "Resident Evil Requiem",
        (
            "生化危机9",
            "恶灵古堡",
            "惡靈古堡",
            "RE9",
        ),
        "cbf0cdaf5212e558b5c33329d860d2d67644d18cd756c476b4cbc574c95c84e2",
    ),
    _game(
        "街头霸王6",
        "Street Fighter 6",
        (
            "街霸6",
            "街頭霸王6",
            "快打旋風6",
            "SF6",
        ),
        "0d7ec0b23a532e3d3ebb8c8a1f8287703d57212b71c97286c954220f1320dba7",
    ),
    _game(
        "哈迪斯2",
        "Hades II",
        (
            "黑帝斯2",
            "哈迪斯II",
            "Hades2",
        ),
        "9fe2cf3cff033f5b6d73b16411865d8bc1e42f8838d356f467d1bcbe4bb0b7f3",
    ),
    _game(
        "空洞骑士 丝之歌",
        "Hollow Knight: Silksong",
        (
            "空洞骑士丝之歌",
            "丝之歌",
            "空洞騎士",
            "絲之歌",
        ),
        "c4b30420e548de5143759a7eb2c8a272304cdd72020b3d07667e6f7d2069a854",
    ),
    _game(
        "空洞骑士",
        "Hollow Knight",
        ("空洞騎士",),
        "91540557d07599fd6b8d63e544320fc682e71ec8d30f2b7c3d13568af18323be",
    ),
    _game(
        "星露谷物语",
        "Stardew Valley",
        (
            "星露谷",
            "星露谷物語",
        ),
        "2c2d14a11ac7ee9439cfc88449360d238db52cedd921ac31309eea04053c08e7",
    ),
    _game(
        "我的世界",
        "Minecraft",
        (
            "我的世界基岩版",
            "当个创世神",
            "當個創世神",
            "MC",
        ),
        "63b7bf23f4770c88042bd79120f18ce6f139f49ab3ab9a0ee105f5e9e4467d62",
        "f87d7f4df76ea03ede6dabdee79ae96a6f9c05201b07fa9fe45196b3692ad476",
    ),
    _game(
        "双人成行",
        "It Takes Two",
        ("雙人成行",),
        "04fc7d4a865dbd9b8b39d19ea329cad3a4e818d41ce1ba84f449d9cac8ad3bbb",
        "1574fe219d48b358d5866cc0540e6f710d942c4e275894ab6f62a32abfd5a94a",
    ),
    _game(
        "胡闹厨房2",
        "Overcooked! 2",
        (
            "分手厨房",
            "煮糊了2",
            "煮过头2",
            "煮過頭2",
            "Overcooked2",
        ),
        "42e5a29914d76769b140f4c58656bd2cec646170bfe5867f9d401a72d1aa5b43",
    ),
    _game(
        "怪物猎人 崛起",
        "Monster Hunter Rise",
        (
            "怪猎崛起",
            "魔物猎人",
            "魔物獵人",
            "崛起",
            "曙光",
            "MHR",
        ),
        "10f565a04c2183b9c9a31365fd7885b991706e7c511e1388d8f1a930504d4edf",
    ),
    _game(
        "潜水员戴夫",
        "Dave the Diver",
        (
            "潛水員戴夫",
            "戴夫",
        ),
        "c94866c17a79c2c8ec8816df7db3433d88f19b880969af491ebe51dc14d4a590",
    ),
    _game(
        "堡垒之夜",
        "Fortnite",
        (
            "堡垒",
            "堡壘之夜",
        ),
        "c5ce2deee2366ff9963102830bebc126fde2486550a320526423d10b1439ece6",
        "d5ef5df2ffcb346ae8448910d224ca2a9f69b85897ac4cd7aabde6397cf7a09f",
    ),
)

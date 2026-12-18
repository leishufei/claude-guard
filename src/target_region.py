"""Derive the overseas timezone and web language from the configured Clash node.

Order of evidence when switching to overseas mode:
1. the real exit of the target node (geolocation of the proxied public IP),
2. the node name (flag emoji, country/city names, ISO codes),
3. the region last applied for the same node,
4. the legacy default (United States, Los Angeles).
The pre-launch device check still compares the result with the real exit, so
a wrong guess can never let Claude start in an inconsistent environment.
"""

import re
from dataclasses import asdict, dataclass

CHINA_WINDOWS_TZ = "China Standard Time"
RESTRICTED_COUNTRIES = {
    "CN", "HK", "MO", "RU", "KP", "IR", "SY", "CU", "BY", "VE"
}


class TargetRegionError(RuntimeError):
    """The target node exits in a region that cannot be used."""


@dataclass(frozen=True)
class TargetRegion:
    country_code: str
    country: str
    city: str
    iana_timezone: str
    timezone_id: str
    languages: str
    source: str = "default"
    node: str = ""

    @property
    def primary_language(self):
        return self.languages.split(",")[0].strip().split("-")[0].lower()

    @property
    def place(self):
        return self.city or self.country

    def describe(self):
        """Short Chinese summary such as “日本 · 东京（ja-JP）”."""
        return "{} · {}（{}）".format(
            self.country, self.place, self.languages.split(",")[0])

    def to_dict(self):
        return asdict(self)

    @staticmethod
    def from_dict(value):
        if not isinstance(value, dict):
            return None
        try:
            region = TargetRegion(**{
                key: str(value.get(key) or "")
                for key in TargetRegion.__dataclass_fields__})
        except TypeError:
            return None
        if (not re.fullmatch(r"[A-Z]{2}", region.country_code)
                or windows_timezone(region.iana_timezone) != region.timezone_id
                or not region.languages):
            return None
        return region


SOURCE_LABELS = {
    "exit_ip": "依据出口 IP 实测",
    "node_name": "依据节点名称推断",
    "saved": "沿用该节点上次的地区",
    "default": "未能识别，使用默认地区",
}

LANGUAGE_LABELS = {
    "en": "英语", "ja": "日语", "ko": "韩语", "zh": "中文", "de": "德语",
    "fr": "法语", "es": "西班牙语", "pt": "葡萄牙语", "it": "意大利语",
    "nl": "荷兰语", "sv": "瑞典语", "nb": "挪威语", "da": "丹麦语",
    "fi": "芬兰语", "pl": "波兰语", "cs": "捷克语", "ro": "罗马尼亚语",
    "el": "希腊语", "hu": "匈牙利语", "uk": "乌克兰语", "tr": "土耳其语",
    "he": "希伯来语", "ar": "阿拉伯语", "th": "泰语", "vi": "越南语",
    "id": "印尼语", "bn": "孟加拉语", "bg": "保加利亚语", "sk": "斯洛伐克语",
    "is": "冰岛语", "si": "僧伽罗语", "ne": "尼泊尔语", "am": "阿姆哈拉语",
}

# country code -> (Chinese name, default IANA zone, default city, Edge languages)
COUNTRIES = {
    "US": ("美国", "America/Los_Angeles", "洛杉矶", "en-US,en"),
    "CA": ("加拿大", "America/Toronto", "多伦多", "en-CA,en"),
    "GB": ("英国", "Europe/London", "伦敦", "en-GB,en"),
    "IE": ("爱尔兰", "Europe/Dublin", "都柏林", "en-IE,en"),
    "JP": ("日本", "Asia/Tokyo", "东京", "ja-JP,ja,en-US,en"),
    "KR": ("韩国", "Asia/Seoul", "首尔", "ko-KR,ko,en-US,en"),
    "SG": ("新加坡", "Asia/Singapore", "新加坡", "en-SG,en"),
    "TW": ("台湾", "Asia/Taipei", "台北", "zh-TW,zh,en-US,en"),
    "DE": ("德国", "Europe/Berlin", "法兰克福", "de-DE,de,en-US,en"),
    "FR": ("法国", "Europe/Paris", "巴黎", "fr-FR,fr,en-US,en"),
    "NL": ("荷兰", "Europe/Amsterdam", "阿姆斯特丹", "nl-NL,nl,en-US,en"),
    "BE": ("比利时", "Europe/Brussels", "布鲁塞尔", "nl-BE,nl,en-US,en"),
    "CH": ("瑞士", "Europe/Zurich", "苏黎世", "de-CH,de,en-US,en"),
    "AT": ("奥地利", "Europe/Vienna", "维也纳", "de-AT,de,en-US,en"),
    "IT": ("意大利", "Europe/Rome", "米兰", "it-IT,it,en-US,en"),
    "ES": ("西班牙", "Europe/Madrid", "马德里", "es-ES,es,en-US,en"),
    "PT": ("葡萄牙", "Europe/Lisbon", "里斯本", "pt-PT,pt,en-US,en"),
    "SE": ("瑞典", "Europe/Stockholm", "斯德哥尔摩", "sv-SE,sv,en-US,en"),
    "NO": ("挪威", "Europe/Oslo", "奥斯陆", "nb-NO,nb,en-US,en"),
    "DK": ("丹麦", "Europe/Copenhagen", "哥本哈根", "da-DK,da,en-US,en"),
    "FI": ("芬兰", "Europe/Helsinki", "赫尔辛基", "fi-FI,fi,en-US,en"),
    "PL": ("波兰", "Europe/Warsaw", "华沙", "pl-PL,pl,en-US,en"),
    "CZ": ("捷克", "Europe/Prague", "布拉格", "cs-CZ,cs,en-US,en"),
    "RO": ("罗马尼亚", "Europe/Bucharest", "布加勒斯特", "ro-RO,ro,en-US,en"),
    "GR": ("希腊", "Europe/Athens", "雅典", "el-GR,el,en-US,en"),
    "HU": ("匈牙利", "Europe/Budapest", "布达佩斯", "hu-HU,hu,en-US,en"),
    "UA": ("乌克兰", "Europe/Kyiv", "基辅", "uk-UA,uk,en-US,en"),
    "TR": ("土耳其", "Europe/Istanbul", "伊斯坦布尔", "tr-TR,tr,en-US,en"),
    "IL": ("以色列", "Asia/Jerusalem", "特拉维夫", "he-IL,he,en-US,en"),
    "AE": ("阿联酋", "Asia/Dubai", "迪拜", "en-AE,en"),
    "SA": ("沙特阿拉伯", "Asia/Riyadh", "利雅得", "ar-SA,ar,en-US,en"),
    "EG": ("埃及", "Africa/Cairo", "开罗", "ar-EG,ar,en-US,en"),
    "IN": ("印度", "Asia/Kolkata", "孟买", "en-IN,en"),
    "PK": ("巴基斯坦", "Asia/Karachi", "卡拉奇", "en-PK,en"),
    "BD": ("孟加拉国", "Asia/Dhaka", "达卡", "bn-BD,bn,en-US,en"),
    "TH": ("泰国", "Asia/Bangkok", "曼谷", "th-TH,th,en-US,en"),
    "VN": ("越南", "Asia/Ho_Chi_Minh", "胡志明市", "vi-VN,vi,en-US,en"),
    "MY": ("马来西亚", "Asia/Kuala_Lumpur", "吉隆坡", "en-MY,en"),
    "ID": ("印度尼西亚", "Asia/Jakarta", "雅加达", "id-ID,id,en-US,en"),
    "PH": ("菲律宾", "Asia/Manila", "马尼拉", "en-PH,en"),
    "AU": ("澳大利亚", "Australia/Sydney", "悉尼", "en-AU,en"),
    "NZ": ("新西兰", "Pacific/Auckland", "奥克兰", "en-NZ,en"),
    "BR": ("巴西", "America/Sao_Paulo", "圣保罗", "pt-BR,pt,en-US,en"),
    "MX": ("墨西哥", "America/Mexico_City", "墨西哥城", "es-MX,es,en-US,en"),
    "AR": ("阿根廷", "America/Argentina/Buenos_Aires", "布宜诺斯艾利斯",
           "es-AR,es,en-US,en"),
    "CL": ("智利", "America/Santiago", "圣地亚哥", "es-CL,es,en-US,en"),
    "CO": ("哥伦比亚", "America/Bogota", "波哥大", "es-CO,es,en-US,en"),
    "PE": ("秘鲁", "America/Lima", "利马", "es-PE,es,en-US,en"),
    "ZA": ("南非", "Africa/Johannesburg", "约翰内斯堡", "en-ZA,en"),
    "NG": ("尼日利亚", "Africa/Lagos", "拉各斯", "en-NG,en"),
    "KE": ("肯尼亚", "Africa/Nairobi", "内罗毕", "en-KE,en"),
    "BG": ("保加利亚", "Europe/Sofia", "索非亚", "bg-BG,bg,en-US,en"),
    "SK": ("斯洛伐克", "Europe/Bratislava", "布拉迪斯拉发", "sk-SK,sk,en-US,en"),
    "LU": ("卢森堡", "Europe/Luxembourg", "卢森堡", "fr-LU,fr,de,en-US,en"),
    "IS": ("冰岛", "Atlantic/Reykjavik", "雷克雅未克", "is-IS,is,en-US,en"),
    "IQ": ("伊拉克", "Asia/Baghdad", "巴格达", "ar-IQ,ar,en-US,en"),
    "LK": ("斯里兰卡", "Asia/Colombo", "科伦坡", "si-LK,si,en-US,en"),
    "NP": ("尼泊尔", "Asia/Kathmandu", "加德满都", "ne-NP,ne,en-US,en"),
    "ET": ("埃塞俄比亚", "Africa/Addis_Ababa", "亚的斯亚贝巴", "am-ET,am,en-US,en"),
}
RESTRICTED_NAMES = {
    "CN": "中国大陆", "HK": "香港", "MO": "澳门", "RU": "俄罗斯", "KP": "朝鲜",
    "IR": "伊朗", "SY": "叙利亚", "CU": "古巴", "BY": "白俄罗斯", "VE": "委内瑞拉",
}

# Chinese display names for cities that proxies commonly exit from.
CITY_NAMES = {
    "los angeles": "洛杉矶", "san jose": "圣何塞", "santa clara": "圣克拉拉",
    "san francisco": "旧金山", "seattle": "西雅图", "portland": "波特兰",
    "fremont": "弗里蒙特", "new york": "纽约", "ashburn": "阿什本",
    "miami": "迈阿密", "atlanta": "亚特兰大", "chicago": "芝加哥",
    "dallas": "达拉斯", "houston": "休斯顿", "denver": "丹佛",
    "phoenix": "凤凰城", "las vegas": "拉斯维加斯", "salt lake city": "盐湖城",
    "kansas city": "堪萨斯城", "honolulu": "檀香山", "toronto": "多伦多",
    "vancouver": "温哥华", "montreal": "蒙特利尔", "london": "伦敦",
    "tokyo": "东京", "osaka": "大阪", "seoul": "首尔", "chuncheon": "春川",
    "singapore": "新加坡", "taipei": "台北", "frankfurt": "法兰克福",
    "frankfurt am main": "法兰克福", "berlin": "柏林", "paris": "巴黎",
    "amsterdam": "阿姆斯特丹", "sydney": "悉尼", "melbourne": "墨尔本",
    "mumbai": "孟买", "dubai": "迪拜", "istanbul": "伊斯坦布尔",
    "kuala lumpur": "吉隆坡", "bangkok": "曼谷", "jakarta": "雅加达",
    "manila": "马尼拉", "sao paulo": "圣保罗", "são paulo": "圣保罗",
}
ZONE_CITY_NAMES = {
    "America/Los_Angeles": "洛杉矶", "America/New_York": "纽约",
    "America/Chicago": "芝加哥", "America/Denver": "丹佛",
    "America/Phoenix": "凤凰城", "America/Anchorage": "安克雷奇",
    "Pacific/Honolulu": "檀香山", "America/Vancouver": "温哥华",
    "Australia/Melbourne": "墨尔本", "Australia/Brisbane": "布里斯班",
    "Australia/Perth": "珀斯",
}

# Node name hints: (pattern, country, optional IANA zone). Most specific first;
# each match is blanked out so "印度尼西亚" cannot also count as "印度".
_NODE_HINTS = (
    (r"洛杉矶|洛杉磯|圣何塞|硅谷|西雅图|旧金山|波特兰|弗里蒙特|美西|拉斯维加斯"
     r"|los ?angeles|san ?jose|silicon ?valley|seattle|san ?francisco|portland"
     r"|fremont|santa ?clara|las ?vegas", "US", "America/Los_Angeles"),
    (r"凤凰城|phoenix", "US", "America/Phoenix"),
    (r"纽约|紐約|美东|阿什本|弗吉尼亚|迈阿密|亚特兰大|新泽西|波士顿|华盛顿"
     r"|new ?york|ashburn|virginia|miami|atlanta|new ?jersey|boston",
     "US", "America/New_York"),
    (r"芝加哥|达拉斯|休斯顿|堪萨斯|美中|chicago|dallas|houston|kansas",
     "US", "America/Chicago"),
    (r"丹佛|盐湖城|denver|salt ?lake", "US", "America/Denver"),
    (r"夏威夷|檀香山|hawaii|honolulu", "US", "Pacific/Honolulu"),
    (r"温哥华|溫哥華|vancouver", "CA", "America/Vancouver"),
    (r"墨尔本|墨爾本|melbourne", "AU", "Australia/Melbourne"),
    (r"美国|美國|united ?states|america", "US", None),
    (r"日本|东京|東京|大阪|japan|tokyo|osaka", "JP", None),
    (r"新加坡|狮城|獅城|singapore", "SG", None),
    (r"韩国|韓國|首尔|首爾|春川|korea|seoul", "KR", None),
    (r"台湾|台灣|台北|新北|彰化|taiwan|taipei", "TW", None),
    (r"英国|英國|伦敦|倫敦|united ?kingdom|britain|england|london", "GB", None),
    (r"德国|德國|法兰克福|法蘭克福|柏林|germany|frankfurt|berlin", "DE", None),
    (r"法国|法國|巴黎|france|paris", "FR", None),
    (r"荷兰|荷蘭|阿姆斯特丹|netherlands|holland|amsterdam", "NL", None),
    (r"加拿大|多伦多|多倫多|蒙特利尔|canada|toronto|montreal", "CA", None),
    (r"澳大利亚|澳大利亞|澳洲|悉尼|australia|sydney", "AU", None),
    (r"新西兰|新西蘭|紐西蘭|new ?zealand|auckland", "NZ", None),
    (r"印度尼西亚|印尼|雅加达|indonesia|jakarta", "ID", None),
    (r"印度|孟买|india|mumbai", "IN", None),
    (r"马来西亚|馬來西亞|吉隆坡|malaysia|kuala ?lumpur", "MY", None),
    (r"泰国|泰國|曼谷|thailand|bangkok", "TH", None),
    (r"越南|胡志明|vietnam|viet ?nam", "VN", None),
    (r"菲律宾|菲律賓|马尼拉|philippines|manila", "PH", None),
    (r"土耳其|伊斯坦布尔|turkey|türkiye|istanbul", "TR", None),
    (r"阿联酋|阿聯酋|迪拜|杜拜|dubai|emirates", "AE", None),
    (r"瑞士|苏黎世|switzerland|zurich", "CH", None),
    (r"意大利|米兰|italy|milan", "IT", None),
    (r"西班牙|马德里|spain|madrid", "ES", None),
    (r"瑞典|斯德哥尔摩|sweden|stockholm", "SE", None),
    (r"巴西|圣保罗|brazil|sao ?paulo", "BR", None),
    (r"阿根廷|argentina", "AR", None),
    (r"墨西哥|mexico", "MX", None),
    (r"爱尔兰|愛爾蘭|都柏林|ireland|dublin", "IE", None),
    (r"波兰|波蘭|华沙|poland|warsaw", "PL", None),
    (r"以色列|israel", "IL", None),
    (r"南非|south ?africa|johannesburg", "ZA", None),
    (r"香港|hong ?kong", "HK", None),
    (r"澳门|澳門|macau|macao", "MO", None),
    (r"俄罗斯|俄羅斯|莫斯科|russia|moscow", "RU", None),
    (r"中国(?!香港|台湾|台灣|澳门|澳門)|中國(?!香港|台灣|澳門)|大陆|回国|china",
     "CN", None),
)
_NODE_HINTS = tuple((re.compile(pattern, re.IGNORECASE), country, zone)
                    for pattern, country, zone in _NODE_HINTS)
# Upper-case ISO / airport codes only, bounded by non-letters ("IEPL" is not IE).
# "CA" is left out on purpose: in node names it usually means California.
_CODE_HINTS = {
    "US": "US", "USA": "US", "JP": "JP", "SG": "SG", "KR": "KR", "TW": "TW",
    "UK": "GB", "GB": "GB", "DE": "DE", "FR": "FR", "NL": "NL", "AU": "AU",
    "NZ": "NZ", "IN": "IN", "TH": "TH", "VN": "VN", "PH": "PH", "MY": "MY",
    "ID": "ID", "TR": "TR", "AE": "AE", "IT": "IT", "ES": "ES", "SE": "SE",
    "CH": "CH", "BR": "BR", "AR": "AR", "MX": "MX", "IE": "IE", "PL": "PL",
    "IL": "IL", "ZA": "ZA", "HK": "HK", "MO": "MO", "RU": "RU", "CN": "CN",
    "LAX": "US", "SJC": "US", "SEA": "US", "SFO": "US", "NYC": "US",
    "JFK": "US", "IAD": "US", "MIA": "US", "ATL": "US", "EWR": "US",
    "ORD": "US", "DFW": "US", "IAH": "US", "NRT": "JP", "HND": "JP",
    "KIX": "JP", "ICN": "KR", "SIN": "SG", "TPE": "TW", "LHR": "GB",
    "FRA": "DE", "AMS": "NL", "CDG": "FR", "SYD": "AU", "YYZ": "CA",
    "YVR": "CA",
}
_CODE_ZONES = {
    "LAX": "America/Los_Angeles", "SJC": "America/Los_Angeles",
    "SEA": "America/Los_Angeles", "SFO": "America/Los_Angeles",
    "NYC": "America/New_York", "JFK": "America/New_York",
    "IAD": "America/New_York", "MIA": "America/New_York",
    "ATL": "America/New_York", "EWR": "America/New_York",
    "ORD": "America/Chicago", "DFW": "America/Chicago",
    "IAH": "America/Chicago", "YVR": "America/Vancouver",
}
_CODE = re.compile(r"(?<![A-Za-z])(" + "|".join(
    sorted(_CODE_HINTS, key=len, reverse=True)) + r")(?![A-Za-z])")
_FLAG = re.compile("([\U0001F1E6-\U0001F1FF])([\U0001F1E6-\U0001F1FF])")
# Generated from Unicode CLDR common/supplemental/windowsZones.xml (+ renamed IANA aliases).
_WINDOWS_ZONES = {
    "AUS Central Standard Time": "Australia/Darwin",
    "AUS Eastern Standard Time": "Australia/Melbourne Australia/Sydney",
    "Afghanistan Standard Time": "Asia/Kabul",
    "Alaskan Standard Time": (
        "America/Anchorage America/Juneau America/Metlakatla America/Nome "
        "America/Sitka America/Yakutat"
    ),
    "Alberta Standard Time": "America/Edmonton America/Inuvik",
    "Aleutian Standard Time": "America/Adak",
    "Altai Standard Time": "Asia/Barnaul",
    "Arab Standard Time": "Asia/Aden Asia/Bahrain Asia/Kuwait Asia/Qatar Asia/Riyadh",
    "Arabian Standard Time": "Asia/Dubai Asia/Muscat",
    "Arabic Standard Time": "Asia/Baghdad",
    "Argentina Standard Time": (
        "America/Argentina/Buenos_Aires America/Argentina/Cordoba "
        "America/Argentina/La_Rioja America/Argentina/Rio_Gallegos "
        "America/Argentina/Salta America/Argentina/San_Juan "
        "America/Argentina/San_Luis America/Argentina/Tucuman "
        "America/Argentina/Ushuaia America/Buenos_Aires America/Catamarca "
        "America/Cordoba America/Jujuy America/Mendoza"
    ),
    "Astrakhan Standard Time": "Europe/Astrakhan Europe/Ulyanovsk",
    "Atlantic Standard Time": (
        "America/Glace_Bay America/Goose_Bay America/Halifax "
        "America/Moncton America/Thule Atlantic/Bermuda"
    ),
    "Aus Central W. Standard Time": "Australia/Eucla",
    "Azerbaijan Standard Time": "Asia/Baku",
    "Azores Standard Time": "America/Scoresbysund Atlantic/Azores",
    "Bahia Standard Time": "America/Bahia",
    "Bangladesh Standard Time": "Asia/Dhaka Asia/Thimphu",
    "Belarus Standard Time": "Europe/Minsk",
    "Bougainville Standard Time": "Pacific/Bougainville",
    "British Columbia Standard Time": "America/Vancouver",
    "Canada Central Standard Time": "America/Regina America/Swift_Current",
    "Cape Verde Standard Time": "Atlantic/Cape_Verde",
    "Caucasus Standard Time": "Asia/Yerevan",
    "Cen. Australia Standard Time": "Australia/Adelaide Australia/Broken_Hill",
    "Central America Standard Time": (
        "America/Belize America/Costa_Rica America/El_Salvador "
        "America/Guatemala America/Managua America/Tegucigalpa "
        "Pacific/Galapagos"
    ),
    "Central Asia Standard Time": "Antarctica/Vostok Asia/Bishkek Asia/Urumqi Indian/Chagos",
    "Central Brazilian Standard Time": "America/Campo_Grande America/Cuiaba",
    "Central Europe Standard Time": (
        "Europe/Belgrade Europe/Bratislava Europe/Budapest Europe/Ljubljana "
        "Europe/Podgorica Europe/Prague Europe/Tirane"
    ),
    "Central European Standard Time": "Europe/Sarajevo Europe/Skopje Europe/Warsaw Europe/Zagreb",
    "Central Pacific Standard Time": (
        "Antarctica/Casey Pacific/Efate Pacific/Guadalcanal Pacific/Kosrae "
        "Pacific/Noumea Pacific/Pohnpei Pacific/Ponape"
    ),
    "Central Standard Time": (
        "America/Chicago America/Indiana/Knox America/Indiana/Tell_City "
        "America/Matamoros America/Menominee America/North_Dakota/Beulah "
        "America/North_Dakota/Center America/North_Dakota/New_Salem "
        "America/Ojinaga America/Rankin_Inlet America/Resolute"
    ),
    "Central Standard Time (Mexico)": (
        "America/Bahia_Banderas America/Chihuahua America/Merida "
        "America/Mexico_City America/Monterrey"
    ),
    "Chatham Islands Standard Time": "Pacific/Chatham",
    "China Standard Time": "Asia/Hong_Kong Asia/Macau Asia/Shanghai",
    "Cuba Standard Time": "America/Havana",
    "E. Africa Standard Time": (
        "Africa/Addis_Ababa Africa/Asmera Africa/Dar_es_Salaam "
        "Africa/Djibouti Africa/Kampala Africa/Mogadishu Africa/Nairobi "
        "Antarctica/Syowa Indian/Antananarivo Indian/Comoro Indian/Mayotte"
    ),
    "E. Australia Standard Time": "Australia/Brisbane Australia/Lindeman",
    "E. Europe Standard Time": "Europe/Chisinau",
    "E. South America Standard Time": "America/Sao_Paulo",
    "Easter Island Standard Time": "Pacific/Easter",
    "Eastern Standard Time": (
        "America/Detroit America/Indiana/Petersburg "
        "America/Indiana/Vincennes America/Indiana/Winamac America/Iqaluit "
        "America/Kentucky/Louisville America/Kentucky/Monticello "
        "America/Louisville America/Nassau America/New_York America/Toronto"
    ),
    "Eastern Standard Time (Mexico)": "America/Cancun",
    "Egypt Standard Time": "Africa/Cairo",
    "Ekaterinburg Standard Time": "Asia/Yekaterinburg",
    "FLE Standard Time": (
        "Europe/Helsinki Europe/Kiev Europe/Kyiv Europe/Mariehamn "
        "Europe/Riga Europe/Sofia Europe/Tallinn Europe/Vilnius"
    ),
    "Fiji Standard Time": "Pacific/Fiji",
    "GMT Standard Time": (
        "Atlantic/Canary Atlantic/Faeroe Atlantic/Faroe Atlantic/Madeira "
        "Europe/Dublin Europe/Guernsey Europe/Isle_of_Man Europe/Jersey "
        "Europe/Lisbon Europe/London"
    ),
    "GTB Standard Time": "Asia/Famagusta Asia/Nicosia Europe/Athens Europe/Bucharest",
    "Georgian Standard Time": "Asia/Tbilisi",
    "Greenland Standard Time": "America/Godthab America/Nuuk",
    "Greenwich Standard Time": (
        "Africa/Abidjan Africa/Accra Africa/Bamako Africa/Banjul "
        "Africa/Bissau Africa/Conakry Africa/Dakar Africa/Freetown "
        "Africa/Lome Africa/Monrovia Africa/Nouakchott Africa/Ouagadougou "
        "America/Danmarkshavn Atlantic/Reykjavik Atlantic/St_Helena"
    ),
    "Haiti Standard Time": "America/Port-au-Prince",
    "Hawaiian Standard Time": "Pacific/Honolulu Pacific/Rarotonga Pacific/Tahiti",
    "India Standard Time": "Asia/Calcutta Asia/Kolkata",
    "Iran Standard Time": "Asia/Tehran",
    "Israel Standard Time": "Asia/Jerusalem",
    "Jordan Standard Time": "Asia/Amman",
    "Kaliningrad Standard Time": "Europe/Kaliningrad",
    "Korea Standard Time": "Asia/Seoul",
    "Libya Standard Time": "Africa/Tripoli",
    "Line Islands Standard Time": "Pacific/Kiritimati",
    "Lord Howe Standard Time": "Australia/Lord_Howe",
    "Magadan Standard Time": "Asia/Magadan",
    "Magallanes Standard Time": "America/Coyhaique America/Punta_Arenas",
    "Manitoba Standard Time": "America/Winnipeg",
    "Marquesas Standard Time": "Pacific/Marquesas",
    "Mauritius Standard Time": "Indian/Mahe Indian/Mauritius Indian/Reunion",
    "Middle East Standard Time": "Asia/Beirut",
    "Montevideo Standard Time": "America/Montevideo",
    "Morocco Standard Time": "Africa/Casablanca Africa/El_Aaiun",
    "Mountain Standard Time": (
        "America/Boise America/Cambridge_Bay America/Ciudad_Juarez "
        "America/Denver"
    ),
    "Mountain Standard Time (Mexico)": "America/Mazatlan",
    "Myanmar Standard Time": "Asia/Rangoon Asia/Yangon Indian/Cocos",
    "N. Central Asia Standard Time": "Asia/Novosibirsk",
    "Namibia Standard Time": "Africa/Windhoek",
    "Nepal Standard Time": "Asia/Kathmandu Asia/Katmandu",
    "New Zealand Standard Time": "Antarctica/McMurdo Pacific/Auckland",
    "Newfoundland Standard Time": "America/St_Johns",
    "Norfolk Standard Time": "Pacific/Norfolk",
    "North Asia East Standard Time": "Asia/Irkutsk",
    "North Asia Standard Time": "Asia/Krasnoyarsk Asia/Novokuznetsk",
    "North Korea Standard Time": "Asia/Pyongyang",
    "Omsk Standard Time": "Asia/Omsk",
    "Pacific SA Standard Time": "America/Santiago",
    "Pacific Standard Time": "America/Los_Angeles",
    "Pacific Standard Time (Mexico)": "America/Tijuana",
    "Pakistan Standard Time": "Asia/Karachi",
    "Paraguay Standard Time": "America/Asuncion",
    "Qyzylorda Standard Time": "Asia/Qyzylorda",
    "Romance Standard Time": (
        "Africa/Ceuta Europe/Brussels Europe/Copenhagen Europe/Madrid "
        "Europe/Paris"
    ),
    "Russia Time Zone 10": "Asia/Srednekolymsk",
    "Russia Time Zone 11": "Asia/Anadyr Asia/Kamchatka",
    "Russia Time Zone 3": "Europe/Samara",
    "Russian Standard Time": "Europe/Kirov Europe/Moscow Europe/Simferopol",
    "SA Eastern Standard Time": (
        "America/Belem America/Cayenne America/Fortaleza America/Maceio "
        "America/Paramaribo America/Recife America/Santarem "
        "Antarctica/Palmer Antarctica/Rothera Atlantic/Stanley"
    ),
    "SA Pacific Standard Time": (
        "America/Bogota America/Cayman America/Coral_Harbour "
        "America/Eirunepe America/Guayaquil America/Jamaica America/Lima "
        "America/Panama America/Rio_Branco"
    ),
    "SA Western Standard Time": (
        "America/Anguilla America/Antigua America/Aruba America/Barbados "
        "America/Blanc-Sablon America/Boa_Vista America/Curacao "
        "America/Dominica America/Grenada America/Guadeloupe America/Guyana "
        "America/Kralendijk America/La_Paz America/Lower_Princes "
        "America/Manaus America/Marigot America/Martinique "
        "America/Montserrat America/Port_of_Spain America/Porto_Velho "
        "America/Puerto_Rico America/Santo_Domingo America/St_Barthelemy "
        "America/St_Kitts America/St_Lucia America/St_Thomas "
        "America/St_Vincent America/Tortola"
    ),
    "SE Asia Standard Time": (
        "Antarctica/Davis Asia/Bangkok Asia/Ho_Chi_Minh Asia/Jakarta "
        "Asia/Phnom_Penh Asia/Pontianak Asia/Saigon Asia/Vientiane "
        "Indian/Christmas"
    ),
    "Saint Pierre Standard Time": "America/Miquelon",
    "Sakhalin Standard Time": "Asia/Sakhalin",
    "Samoa Standard Time": "Pacific/Apia",
    "Sao Tome Standard Time": "Africa/Sao_Tome",
    "Saratov Standard Time": "Europe/Saratov",
    "Singapore Standard Time": (
        "Asia/Brunei Asia/Kuala_Lumpur Asia/Kuching Asia/Makassar "
        "Asia/Manila Asia/Singapore"
    ),
    "South Africa Standard Time": (
        "Africa/Blantyre Africa/Bujumbura Africa/Gaborone Africa/Harare "
        "Africa/Johannesburg Africa/Kigali Africa/Lubumbashi Africa/Lusaka "
        "Africa/Maputo Africa/Maseru Africa/Mbabane"
    ),
    "South Sudan Standard Time": "Africa/Juba",
    "Sri Lanka Standard Time": "Asia/Colombo",
    "Sudan Standard Time": "Africa/Khartoum",
    "Syria Standard Time": "Asia/Damascus",
    "Taipei Standard Time": "Asia/Taipei",
    "Tasmania Standard Time": "Antarctica/Macquarie Australia/Hobart",
    "Tocantins Standard Time": "America/Araguaina",
    "Tokyo Standard Time": "Asia/Dili Asia/Jayapura Asia/Tokyo Pacific/Palau",
    "Tomsk Standard Time": "Asia/Tomsk",
    "Tonga Standard Time": "Pacific/Tongatapu",
    "Transbaikal Standard Time": "Asia/Chita",
    "Turkey Standard Time": "Europe/Istanbul",
    "Turks And Caicos Standard Time": "America/Grand_Turk",
    "US Eastern Standard Time": (
        "America/Indiana/Indianapolis America/Indiana/Marengo "
        "America/Indiana/Vevay America/Indianapolis"
    ),
    "US Mountain Standard Time": (
        "America/Creston America/Dawson_Creek America/Fort_Nelson "
        "America/Hermosillo America/Phoenix"
    ),
    "UTC+12": (
        "Pacific/Funafuti Pacific/Kwajalein Pacific/Majuro Pacific/Nauru "
        "Pacific/Tarawa Pacific/Wake Pacific/Wallis"
    ),
    "UTC+13": "Pacific/Enderbury Pacific/Fakaofo",
    "UTC-02": "America/Noronha Atlantic/South_Georgia",
    "UTC-08": "Pacific/Pitcairn",
    "UTC-09": "Pacific/Gambier",
    "UTC-11": "Pacific/Midway Pacific/Niue Pacific/Pago_Pago",
    "Ulaanbaatar Standard Time": "Asia/Ulaanbaatar",
    "Venezuela Standard Time": "America/Caracas",
    "Vladivostok Standard Time": "Asia/Ust-Nera Asia/Vladivostok",
    "Volgograd Standard Time": "Europe/Volgograd",
    "W. Australia Standard Time": "Australia/Perth",
    "W. Central Africa Standard Time": (
        "Africa/Algiers Africa/Bangui Africa/Brazzaville Africa/Douala "
        "Africa/Kinshasa Africa/Lagos Africa/Libreville Africa/Luanda "
        "Africa/Malabo Africa/Ndjamena Africa/Niamey Africa/Porto-Novo "
        "Africa/Tunis"
    ),
    "W. Europe Standard Time": (
        "Arctic/Longyearbyen Europe/Amsterdam Europe/Andorra Europe/Berlin "
        "Europe/Busingen Europe/Gibraltar Europe/Luxembourg Europe/Malta "
        "Europe/Monaco Europe/Oslo Europe/Rome Europe/San_Marino "
        "Europe/Stockholm Europe/Vaduz Europe/Vatican Europe/Vienna "
        "Europe/Zurich"
    ),
    "W. Mongolia Standard Time": "Asia/Hovd",
    "West Asia Standard Time": (
        "Antarctica/Mawson Asia/Almaty Asia/Aqtau Asia/Aqtobe Asia/Ashgabat "
        "Asia/Atyrau Asia/Dushanbe Asia/Oral Asia/Qostanay Asia/Samarkand "
        "Asia/Tashkent Indian/Kerguelen Indian/Maldives"
    ),
    "West Bank Standard Time": "Asia/Gaza Asia/Hebron",
    "West Pacific Standard Time": (
        "Antarctica/DumontDUrville Pacific/Chuuk Pacific/Guam "
        "Pacific/Port_Moresby Pacific/Saipan Pacific/Truk"
    ),
    "Yakutsk Standard Time": "Asia/Khandyga Asia/Yakutsk",
    "Yukon Standard Time": "America/Dawson America/Whitehorse",
}


def _zone_lookup():
    table = {}
    for windows_name, zones in _WINDOWS_ZONES.items():
        for zone in zones.split():
            table.setdefault(zone, windows_name)
    return table


_IANA_TO_WINDOWS = _zone_lookup()
DEFAULT_REGION = TargetRegion(
    "US", "美国", "洛杉矶", "America/Los_Angeles", "Pacific Standard Time",
    "en-US,en", "default")


def windows_timezone(iana_timezone):
    """Map an IANA zone to the Windows timezone id used by tzutil."""
    return _IANA_TO_WINDOWS.get(str(iana_timezone or "").strip(), "")


def language_label(languages):
    primary = str(languages or "").split(",")[0].strip().split("-")[0].lower()
    return LANGUAGE_LABELS.get(primary, primary or "未知")


def is_restricted(country_code):
    return str(country_code or "").upper() in RESTRICTED_COUNTRIES


def restricted_message(country_code, where="目标节点出口"):
    code = str(country_code or "").upper()
    name = RESTRICTED_NAMES.get(code, code)
    return ("{}位于{}，Claude 不支持该地区，无法作为海外环境使用。"
            "请在“节点与 IP 设置”中更换节点。".format(where, name))


def region_for(country_code, iana_timezone="", city="", source="default",
               node=""):
    """Build a region from a country code and an optional observed zone/city.

    Returns None when the country is unknown and no usable zone was given,
    and raises TargetRegionError for regions Claude does not serve.
    """
    code = str(country_code or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", code):
        return None
    if is_restricted(code):
        raise TargetRegionError(restricted_message(code))
    known = COUNTRIES.get(code)
    zone = str(iana_timezone or "").strip()
    if not windows_timezone(zone):
        zone = known[1] if known else ""
    windows_name = windows_timezone(zone)
    if not windows_name or windows_name == CHINA_WINDOWS_TZ:
        return None
    if known:
        country, _zone, default_city, languages = known
    else:
        country, default_city, languages = code, "", "en-US,en"
    city_text = " ".join(str(city or "").split())[:40]
    display_city = (CITY_NAMES.get(city_text.lower()) or city_text
                    or ZONE_CITY_NAMES.get(zone)
                    or (default_city if zone == (known or ("", ""))[1] else "")
                    or zone.rsplit("/", 1)[-1].replace("_", " "))
    return TargetRegion(code, country, display_city, zone, windows_name,
                        languages, source, str(node or ""))


def infer_from_node_name(node):
    """Guess the exit region from a node name; None when absent or ambiguous."""
    text = str(node or "")
    if not text.strip():
        return None
    flags = {chr(ord(first) - 0x1F1E6 + 65) + chr(ord(second) - 0x1F1E6 + 65)
             for first, second in _FLAG.findall(text)}
    flags = {"GB" if code == "UK" else code for code in flags}
    text = _FLAG.sub(" ", text)
    countries = {}
    for pattern, country, zone in _NODE_HINTS:
        if pattern.search(text):
            countries.setdefault(country, zone)
            if zone and not countries[country]:
                countries[country] = zone
            text = pattern.sub(" ", text)
    for match in _CODE.finditer(text):
        token = match.group(1)
        country = _CODE_HINTS[token]
        zone = _CODE_ZONES.get(token)
        countries.setdefault(country, zone)
        if zone and not countries[country]:
            countries[country] = zone
    if len(flags) > 1:
        return None
    if flags:
        country = next(iter(flags))
        zone = countries.get(country)
    elif len(countries) == 1:
        country, zone = next(iter(countries.items()))
    else:
        return None
    return region_for(country, zone or "", "", "node_name", node)


def _read_trace(client, url):
    import risk_check
    text = risk_check.fetch_text(client, url)
    ip = re.search(r"^ip=([^\r\n]+)", text, flags=re.MULTILINE)
    loc = re.search(r"^loc=([A-Za-z]{2})[ \t]*$", text, flags=re.MULTILINE)
    return (risk_check.public_ipv4(ip.group(1).strip()) if ip else "",
            loc.group(1).upper() if loc else "")


def detect_exit_region(proxy_port, node="", timeout=8.0, client=None):
    """Geolocate the real exit of the current Clash route; None when unknown."""
    import risk_check
    client = client or risk_check.HttpClient(
        total_timeout=timeout, proxy_port=proxy_port)
    ip, trace_country = _read_trace(client, risk_check.CLAUDE_TRACE_URL)
    if not ip:
        ip, trace_country = _read_trace(client, risk_check.CLOUDFLARE_TRACE_URL)
    if not ip:
        return None
    risk = risk_check.fetch_json(
        client, risk_check.SITE_URL + "/api/iprisk/" + ip) or {}
    country = str(risk.get("countryCode") or "")
    zone = str(risk.get("timezone") or "")
    city = str(risk.get("city") or "")
    if not re.fullmatch(r"[A-Za-z]{2}", country) or not zone:
        geography = risk_check.fetch_json(
            client, risk_check.SITE_URL + "/api/geoip/" + ip) or {}
        if not re.fullmatch(r"[A-Za-z]{2}", country):
            country = str(geography.get("country_code") or "")
        zone = zone or str(geography.get("timezone") or "")
        city = city or str(geography.get("city") or "")
    if not re.fullmatch(r"[A-Za-z]{2}", country):
        country = trace_country
    if is_restricted(country):
        raise TargetRegionError(restricted_message(country))
    return region_for(country, zone, city, "exit_ip", node)


def applied_region(settings=None):
    """The region last written to Windows/Edge for overseas mode."""
    if settings is None:
        import risk_check
        settings = risk_check.load_settings()
    stored = settings.get("appliedRegion") if isinstance(settings, dict) else None
    return TargetRegion.from_dict(stored) or DEFAULT_REGION


def predicted_region(node, settings=None):
    """What overseas mode will most likely use for ``node`` (for display)."""
    applied = applied_region(settings)
    node = str(node or "").strip()
    if node and applied.node == node and applied.source != "default":
        return applied
    try:
        guess = infer_from_node_name(node)
    except TargetRegionError:
        raise
    return guess or DEFAULT_REGION


def resolve_for_switch(node, proxy_port, progress=None, settings=None,
                       detect=None):
    """Pick the region for a switch, preferring the measured exit location."""
    node = str(node or "").strip()
    detect = detect or detect_exit_region
    measured = None
    try:
        measured = detect(proxy_port, node)
    except TargetRegionError:
        raise
    except Exception:
        measured = None
    if measured is not None:
        return measured
    if progress:
        progress("未能实测出口地区，改为依据节点名称判断时区与语言…")
    guess = infer_from_node_name(node)
    if guess is not None:
        return guess
    applied = applied_region(settings)
    if node and applied.node == node and applied.source != "default":
        return TargetRegion(**{**applied.to_dict(), "source": "saved"})
    return TargetRegion(**{**DEFAULT_REGION.to_dict(), "node": node})


def save_applied_region(region):
    import risk_check
    return risk_check.save_settings(
        {"appliedRegion": region.to_dict() if region else None})

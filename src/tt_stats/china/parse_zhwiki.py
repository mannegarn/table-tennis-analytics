"""Parser for ``zh.wikipedia.org`` Chinese domestic table tennis brackets.

Targets MediaWiki ``action=parse&prop=wikitext`` JSON responses such as
``中华人民共和国第十五届运动会乒乓球比赛 (成年组)``.
"""

from __future__ import annotations

import re
from typing import Any

from tt_stats.core.logging_config import get_logger

logger = get_logger(__name__)

# Curated Traditional-to-Simplified character pairs covering Chinese table
# tennis player names and provinces found on zh.wikipedia.org.
_TRAD_CHARS = (
    "東欽詩棟馬龍勵陳劉藝穎澤凱飛國華陽遼寧廣陝蘇門孫銘錢張楊黃鎮鈞濤傑"
    "顥樺趙釗聰鄭鋒嚴儼啓啟遠鵬勝偉繼碩鈺勛勳輝聞軒暢夢齊樂靜瑤曉麗潔瑩"
    "韻語雙單決賽強輪區隊銅牌戰團體組錦標運會屆濱雲貴蘭慶義漢濟銀鐵鋼衛"
    "銳榮軍開關萬豐葉盧羅鄧許謝韓馮蕭鍾韋譚鄒龔賈賴湯龐喬賀顧魯蔣蔡閻閆"
    "邊莊藍麥溫陸應紀連遲達進選鄺繆婁闞儲竇黨歐書亞億優傳倫儀創剛劍堅堯"
    "奧嫻寬寶實帥彥徹恆悅愛憲懷揚晉曄楓權歡毅潤瀅瀟灝煥煒煜燦爍環璿瓊禎"
    "穩競節範紅純紹維綺綠緒緯練緣繽續耀聯聲騰興葦蓮融裕觀計誠謙謹譽貞貫"
    "資賢賦質贊贏躍輩輯農迅適遺邁還鄰錫鑑長閃閉閏閒閔閱闡陰隨隱雅電響順"
    "頌預領頤頭題顏願顯風飄馳駿騎驍驕驗驚鳳鳴鴻鶴鷹黎龜縱車詠諾"
)
_SIMP_CHARS = (
    "东钦诗栋马龙励陈刘艺颖泽凯飞国华阳辽宁广陕苏门孙铭钱张杨黄镇钧涛杰"
    "颢桦赵钊聪郑锋严俨启启远鹏胜伟继硕钰勋勋辉闻轩畅梦齐乐静瑶晓丽洁莹"
    "韵语双单决赛强轮区队铜牌战团体组锦标运会届滨云贵兰庆义汉济银铁钢卫"
    "锐荣军开关万丰叶卢罗邓许谢韩冯肖钟韦谭邹龚贾赖汤庞乔贺顾鲁蒋蔡阎闫"
    "边庄蓝麦温陆应纪连迟达进选邝缪娄阚储窦党欧书亚亿优传伦仪创刚剑坚尧"
    "奥娴宽宝实帅彦彻恒悦爱宪怀扬晋晔枫权欢毅润滢潇灏焕炜煜灿烁环璇琼祯"
    "稳竞节范红纯绍维绮绿绪纬练缘缤续耀联声腾兴苇莲融裕观计诚谦谨誉贞贯"
    "资贤赋质赞赢跃辈辑农迅适遗迈还邻锡鉴长闪闭闰闲闵阅阐阴随隐雅电响顺"
    "颂预领颐头题颜愿显风飘驰骏骑骁骄验惊凤鸣鸿鹤鹰黎龟纵车咏诺"
)
_TRAD_TO_SIMP = str.maketrans(_TRAD_CHARS, _SIMP_CHARS)

_TEMPLATE_START_RE = re.compile(
    r"\{\{\s*(?:32TeamBracket|16TeamBracket|8TeamBracket|4TeamBracket)\b"
)
_PARAM_LINE_RE = re.compile(r"^\|\s*([A-Za-z0-9_-]+)\s*=\s*(.*)$")
_WIKI_LINK_RE = re.compile(r"\[\[(?:[^|\]]+\|)?([^\]]+)\]\]")
_FONT_COLOR_RE = re.compile(r"\{\{\s*font\s+color\s*\|[^|}]+\|([^}]+)\}\}", re.I)
_PROVINCE_RE = re.compile(r"[\uff08(]([^\uff09)]+)[\uff09)]")
_ROUND_LABEL_MAP: tuple[tuple[str, str], ...] = (
    ("铜牌", "BRONZE"),
    ("季军", "BRONZE"),
    ("四强", "SF"),
    ("半决赛", "SF"),
    ("八强", "QF"),
    ("1/4", "QF"),
    ("16强", "R16"),
    ("十六强", "R16"),
    ("1/8", "R16"),
    ("32强", "R32"),
    ("三十二强", "R32"),
    ("1/16", "R32"),
    ("64强", "R64"),
    ("六十四强", "R64"),
    ("1/32", "R64"),
    ("金牌", "F"),
    ("决赛", "F"),
)
_PROVINCE_TO_IOC: dict[str, str] = {
    "香港": "HKG",
    "中国香港": "HKG",
    "澳门": "MAC",
    "中国澳门": "MAC",
    "台湾": "TPE",
    "中华台北": "TPE",
}
_BYE_TOKENS = ("轮空", "bye")


def to_simplified(text: str) -> str:
    """Normalize known Traditional Chinese characters to Simplified Chinese."""
    return text.translate(_TRAD_TO_SIMP)


def _extract_bracket_templates(section_wikitext: str) -> list[str]:
    """Extract brace-balanced ``*TeamBracket`` template blocks in document order."""
    blocks: list[str] = []
    for match in _TEMPLATE_START_RE.finditer(section_wikitext):
        start = match.start()
        depth = 0
        pos = start
        while pos < len(section_wikitext) - 1:
            pair = section_wikitext[pos : pos + 2]
            if pair == "{{":
                depth += 1
                pos += 2
            elif pair == "}}":
                depth -= 1
                pos += 2
                if depth == 0:
                    blocks.append(section_wikitext[start:pos])
                    break
            else:
                pos += 1
    return blocks


def _clean_player_cell(raw: str) -> tuple[str | None, str | None]:
    """Parse one MediaWiki bracket cell into ``(simplified_name, province)``."""
    text = raw.strip()
    if not text:
        return None, None
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"<ref[^>]*>.*?</ref>|<ref[^/]*/>", "", text, flags=re.S)
    text = _FONT_COLOR_RE.sub(r"\1", text)
    text = _WIKI_LINK_RE.sub(r"\1", text)

    province: str | None = None
    prov_match = _PROVINCE_RE.search(text)
    if prov_match:
        province = to_simplified(prov_match.group(1).strip())

    text = re.split(r"<br\s*/?>", text, maxsplit=1, flags=re.I)[0]
    text = _PROVINCE_RE.sub("", text)
    text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = text.replace("'''", "").replace("''", "")
    text = re.sub(r"\s+", "", text).strip()
    text = to_simplified(text)

    if not text or any(tok in text.lower() for tok in _BYE_TOKENS):
        return None, province
    return text, province


def _map_round_label(
    raw_label: str | None, *, fallback_rd: str, is_final_bracket: bool
) -> str:
    """Map a Chinese MediaWiki round header to a canonical round code."""
    label = to_simplified((raw_label or "").strip())
    for needle, code in _ROUND_LABEL_MAP:
        if needle in label:
            return code
    if fallback_rd == "RD2b":
        return "BRONZE"
    if is_final_bracket:
        return "SF" if fallback_rd == "RD1" else "F"
    return {
        "RD1": "R64",
        "RD2": "R32",
        "RD3": "R16",
        "RD4": "QF",
    }.get(fallback_rd, fallback_rd)


def _country_for_province(province: str | None) -> str:
    if province is None:
        return "CHN"
    return _PROVINCE_TO_IOC.get(province, "CHN")


def _extract_section(
    wikitext: str, start_heading_re: str, end_heading_re: str | None
) -> str:
    start_m = re.search(start_heading_re, wikitext, re.M)
    if not start_m:
        return ""
    rest = wikitext[start_m.end() :]
    if end_heading_re is None:
        return rest
    end_m = re.search(end_heading_re, rest, re.M)
    return rest[: end_m.start()] if end_m else rest


def parse_zhwiki_national_games(
    api_payload: dict[str, Any],
    *,
    event_key: str,
    best_of: int = 7,
) -> dict[str, Any]:
    """Parse 15th National Games Adult Singles brackets from zh.wikipedia JSON.

    Args:
        api_payload: JSON returned by ``zh.wikipedia.org/w/api.php?action=parse``.
        event_key: Stable event identifier (e.g. ``2025_national_games_adult``).
        best_of: Singles match format (default ``7`` for National Games adult singles).

    Returns:
        Normalized ``ingest_china`` payload dict with ``ties``, ``matches``,
        ``players``, ``linked_player_slugs``, and ``page_revid``.
    """
    parse_obj = api_payload.get("parse")
    if not isinstance(parse_obj, dict):
        raise ValueError("Missing 'parse' object in zh.wikipedia API response")
    wikitext_obj = parse_obj.get("wikitext")
    wikitext = wikitext_obj.get("*") if isinstance(wikitext_obj, dict) else wikitext_obj
    if not isinstance(wikitext, str) or not wikitext.strip():
        raise ValueError("Empty wikitext in zh.wikipedia API response")

    sections: list[tuple[str, str, str]] = [
        (
            "M",
            r"^==\s*男[單单](?:[籤签]表|打)\s*==\s*$",
            r"^==[^=]",
        ),
        (
            "F",
            r"^==\s*女[單单](?:[籤签]表|打)\s*==\s*$",
            r"^==[^=]",
        ),
    ]

    matches: list[dict[str, Any]] = []
    players_by_id: dict[str, dict[str, Any]] = {}

    for gender, start_re, end_re in sections:
        section_text = _extract_section(wikitext, start_re, end_re)
        if not section_text:
            logger.warning(
                "zhwiki_section_missing",
                extra={"event_key": event_key, "gender": gender},
            )
            continue

        brackets = _extract_bracket_templates(section_text)
        for bracket_idx, block in enumerate(brackets, start=1):
            is_final_bracket = "4TeamBracket" in block[:40]
            params: dict[str, str] = {}
            for line in block.splitlines():
                pm = _PARAM_LINE_RE.match(line.strip())
                if pm:
                    params[pm.group(1)] = pm.group(2).strip()

            round_keys = sorted(
                set(re.findall(r"\|\s*(RD\d+b?)-team\d+", block)),
                key=lambda k: (int(re.sub(r"\D", "", k)), k.endswith("b")),
            )
            for rd_key in round_keys:
                raw_round_label = params.get(rd_key, "")
                round_code = _map_round_label(
                    raw_round_label,
                    fallback_rd=rd_key,
                    is_final_bracket=is_final_bracket,
                )
                slot_str_by_num: dict[int, str] = {}
                for raw_num in re.findall(rf"\|\s*{rd_key}-team(\d+)", block):
                    slot_str_by_num[int(raw_num)] = raw_num
                if not slot_str_by_num:
                    continue
                max_slot = max(slot_str_by_num)
                for odd_num in range(1, max_slot + 1, 2):
                    even_num = odd_num + 1
                    slot1 = slot_str_by_num.get(odd_num)
                    slot2 = slot_str_by_num.get(even_num)
                    if slot1 is None or slot2 is None:
                        continue
                    p1_name, p1_prov = _clean_player_cell(
                        params.get(f"{rd_key}-team{slot1}", "")
                    )
                    p2_name, p2_prov = _clean_player_cell(
                        params.get(f"{rd_key}-team{slot2}", "")
                    )
                    if p1_name is None or p2_name is None:
                        continue

                    games: list[dict[str, int]] = []
                    for gnum in range(1, best_of + 1):
                        raw_a = params.get(f"{rd_key}-score{slot1}-{gnum}", "")
                        raw_b = params.get(f"{rd_key}-score{slot2}-{gnum}", "")
                        clean_a = re.sub(r"'+", "", raw_a).strip()
                        clean_b = re.sub(r"'+", "", raw_b).strip()
                        if (
                            clean_a.isascii()
                            and clean_a.isdigit()
                            and clean_b.isascii()
                            and clean_b.isdigit()
                        ):
                            games.append(
                                {
                                    "game_number": len(games) + 1,
                                    "p1_points": int(clean_a),
                                    "p2_points": int(clean_b),
                                }
                            )

                    if not games:
                        continue

                    g1_won = sum(1 for g in games if g["p1_points"] > g["p2_points"])
                    g2_won = sum(1 for g in games if g["p2_points"] > g["p1_points"])

                    p1_id = f"zhw:{event_key}:{gender}:{p1_name}"
                    p2_id = f"zhw:{event_key}:{gender}:{p2_name}"
                    p1_ioc = _country_for_province(p1_prov)
                    p2_ioc = _country_for_province(p2_prov)

                    for pid, pname, pioc, pprov in (
                        (p1_id, p1_name, p1_ioc, p1_prov),
                        (p2_id, p2_name, p2_ioc, p2_prov),
                    ):
                        existing = players_by_id.get(pid)
                        if existing is None or (
                            existing["team_name"] is None and pprov is not None
                        ):
                            players_by_id[pid] = {
                                "source_player_id": pid,
                                "player_name": pname,
                                "player_name_zh": pname,
                                "player_slug": None,
                                "gender_category": gender,
                                "country_code": pioc,
                                "team_name": pprov,
                            }

                    slot1_id = f"{odd_num:02d}"
                    slot2_id = f"{even_num:02d}"
                    match_id = (
                        f"{event_key}:{gender}:B{bracket_idx}"
                        f":{round_code}:{slot1_id}v{slot2_id}"
                    )
                    matches.append(
                        {
                            "source_match_id": match_id,
                            "tie_key": None,
                            "is_team_rubber": False,
                            "rubber_number": None,
                            "discipline": "singles",
                            "gender_category": gender,
                            "round_code": round_code,
                            "round_label": to_simplified(raw_round_label) or round_code,
                            "round_number": None,
                            "match_format": f"best_of_{best_of}",
                            "best_of": best_of,
                            "scheduled_games": None,
                            "p1_source_player_id": p1_id,
                            "p1_player_name": p1_name,
                            "p1_player_slug": None,
                            "p1_country_code": p1_ioc,
                            "p1_team_name": p1_prov,
                            "p2_source_player_id": p2_id,
                            "p2_player_name": p2_name,
                            "p2_player_slug": None,
                            "p2_country_code": p2_ioc,
                            "p2_team_name": p2_prov,
                            "p1_partner_name": None,
                            "p2_partner_name": None,
                            "games_won_p1": g1_won,
                            "games_won_p2": g2_won,
                            "overall_score_raw": f"{g1_won}-{g2_won}",
                            "result_suffix": None,
                            "games": games,
                        }
                    )

    return {
        "upstream_source": "zh_wikipedia",
        "parser_version": 1,
        "page_revid": parse_obj.get("revid"),
        "page_title": parse_obj.get("title"),
        "ties": [],
        "matches": matches,
        "players": sorted(players_by_id.values(), key=lambda p: p["source_player_id"]),
        "linked_player_slugs": [],
    }

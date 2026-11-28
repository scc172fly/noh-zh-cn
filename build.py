# /// script
# requires-python = ">=3.12"
# dependencies = ["fonttools==4.69.1"]
# ///
"""Build the local HoN Reborn 0.13.5 Simplified Chinese resource pack."""

import argparse
from codecs import BOM_UTF8
import hashlib
import io
import json
import os
import re
import struct
import subprocess
import zipfile
import zlib
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont


PROJECT = Path(__file__).resolve().parent
BASE_TABLE = "stringtables/interface_en.str"
BASE_RESOURCES = "core_en.resources"
CHINESE = "zh"
REGIONS = "ui/scripts/fe3/regions.lua"
LANG_SELECTOR = "ui/fe3/templates/language_select_templates.package"
MOTD_PANEL = "ui/fe3/sections/motd.package"
FONT_RESOURCE = "core/fonts/hon_zh_cn.ttf"
SMALL_FONT_RESOURCE = "core/fonts/hon_zh_cn_medium.ttf"
NEWS_JS = "preact/dist/index.js"
SHOP_GUIDES = "ui/scripts/game/game_shop_guides.lua"
LOBBY_SCRIPT = "ui/scripts/fe3/main.lua"
MATCHMAKING_SCRIPT = "ui/scripts/fe3/matchmaking.lua"
MATCHMAKING_TEMPLATES = "ui/fe3/templates/matchmaking_templates.package"
TEST_SUITE_SCRIPT = "ui/test_suite/test_suite.lua"
TEST_SUITE_TEMPLATES = "ui/test_suite/test_suite.package"
MINIMAP_TEMPLATES = "ui/hd_ui/templates/minimap_templates.package"
MARKETPLACE_ANNOUNCEMENTS = "ui/scripts/fe3/marketplace_announce.lua"
HOSTED_GAMES_SCRIPT = "ui/scripts/fe3/player_hosted.lua"
DRAFT_LOBBY_SCRIPT = "ui/scripts/fe3/game_lobby.lua"
MOTD_URL = "https://hon-public.juvio.com/motd/remote.zip"
MOTD_SHA256 = "040f6d09f23b2f87ea5d157a04786dc6a651581ff15fba7e355ce226aed2dfd7"
ENGLISH_FALLBACK_TABLES = {
    "bot_messages": 0xB110C859,
    "entities": 0x9BD84B28,
    "game_messages": 0x345A7540,
    "interface_test_suite": 0x5764005,
}
SOURCE_CRCS = {
    BASE_TABLE: 0xE778226A,
    BASE_RESOURCES: 0x3ABDFD0E,
    "core_th.resources": 0x3ABDFD0E,
    "stringtables/interface_th.str": 0x79F32309,
    REGIONS: 0x51B86974,
    LANG_SELECTOR: 0xC6CCBBD6,
    "juvio_options.json": 0x0F6D4E50,
    "ui/options.interface": 0x2097DC50,
    "ui/fe3/sections/system_bar.package": 0xDD5BE8BC,
    "ui/fe3/sections/communicator.package": 0x48D80855,
    "ui/fe3/sections/bottom_bar.package": 0xF3AC184D,
    MOTD_PANEL: 0x12FC5895,
    "ui/fe3/sections/marketplace_announce.package": 0x13F71C9B,
    "ui/scripts/fe3/communicator.lua": 0x7C0C441C,
    "ui/scripts/shared/options_manager.lua": 0xAFF20365,
    "ui/scripts/shared/avoid_player.lua": 0x064DDED9,
    "ui/scripts/fe3/notifications_v2.lua": 0x582EB69E,
    "ui/scripts/game/clientinfo.lua": 0x4B0911F7,
    "ui/scripts/game/game.lua": 0xD18E140C,
    "ui/scripts/game/game_shop_hd.lua": 0x30F02037,
    SHOP_GUIDES: 0x9F828618,
    LOBBY_SCRIPT: 0x93090E0C,
    MATCHMAKING_SCRIPT: 0x31F10435,
    MATCHMAKING_TEMPLATES: 0xA80EC56B,
    TEST_SUITE_SCRIPT: 0x6AE0CB05,
    MINIMAP_TEMPLATES: 0xD5D42BA4,
    TEST_SUITE_TEMPLATES: 0x138A867F,
    MARKETPLACE_ANNOUNCEMENTS: 0xB1275E4B,
    HOSTED_GAMES_SCRIPT: 0x2B8B6EA2,
    DRAFT_LOBBY_SCRIPT: 0x3967E0AA,
    "ui/fe3/sections/login_form.package": 0x7E41F3FB,
    "ui/fe3/templates/itemlist_templates.package": 0x3DF19869,
    "ui/hd_ui/sections/game_shop_hd_classic_section.package": 0xC9277ED9,
    "ui/hd_ui/templates/game_shop_hd_modern_templates.package": 0x14BC1781,
    "ui/hd_ui/templates/vanity_templates.package": 0x0D7C2C8A,
    "ui/fe3/templates/store_featured_templates.package": 0xFF9C60CE,
    "ui/hd_ui/sections/kick_player.package": 0x35C7D591,
    "ui/hd_ui/templates/heroframe_templates.package": 0x8356E170,
    "ui/scripts/game/ig_vanity_shop.lua": 0xC08C8918,
    "ui/hd_ui/templates/options_manager_templates.package": 0xD5C7489F,
    "stringtables/client_messages_en.str": 0xD8DECD79,
    **{f"stringtables/{table}_en.str": crc for table, crc in ENGLISH_FALLBACK_TABLES.items()},
    NEWS_JS: 0x9BE09D9F,
}
ENTRY = re.compile(r"^([\w.:-]+)([ \t]+)(.*)$")
TOKENS = re.compile(r"\{[^{}]+\}|\^[0-9]{3}|\^[a-zA-Z*;!~]|\\+(?:[nrt]|\\)")
REVIEW_NUMBERS = re.compile(r"[-+]?\d+(?:[.,]\d+)*(?:%)?")
UI_FONTS = re.compile(r"/core/fonts/hon_(?:cond_|bold_)?intl\.ttf")
FONT_FACE = re.compile(r'(<fontface file="[^"]+">)(.*?)(</fontface>)', re.DOTALL)
GENERATED_ENTRY = re.compile(r"^([\w.:-]+[ \t]+)(\S.*?)(\s*)$")
NATIVE_LABEL = re.compile(r'(\b(?:label|content|tooltip)=")([^"\r\n]+)(")')


def read_resource(archive, name, expected_crc=None):
    info = archive.getinfo(name)
    if expected_crc is None:
        expected_crc = SOURCE_CRCS[name]
    if info.CRC != expected_crc:
        raise ValueError(f"{name} differs from the tested 0.13.5 resource")
    if info.compress_type != 93:
        return archive.read(name)

    archive.fp.seek(info.header_offset)
    header = archive.fp.read(30)
    if header[:4] != b"PK\x03\x04":
        raise ValueError(f"Invalid local ZIP header for {name}")
    name_size, extra_size = struct.unpack_from("<HH", header, 26)
    archive.fp.seek(name_size + extra_size, os.SEEK_CUR)
    compressed = archive.fp.read(info.compress_size)
    data = subprocess.run(
        [
            "node",
            "-e",
            "process.stdout.write(require('node:zlib').zstdDecompressSync("
            "require('node:fs').readFileSync(0)))",
        ],
        input=compressed,
        stdout=subprocess.PIPE,
        check=True,
    ).stdout
    if len(data) != info.file_size or zlib.crc32(data) != info.CRC:
        raise ValueError(f"ZIP member integrity check failed for {name}")
    return data


def read_translations(*filenames):
    translations = {}
    for filename in filenames:
        for line in (PROJECT / filename).read_text(encoding="utf-8").splitlines():
            key, value = line.split("\t", 1)
            if key in translations or not value.strip():
                raise ValueError(f"Duplicate key or empty translation: {key}")
            translations[key] = value
    return translations


def read_reviewed_translations():
    reviewed = {}
    path = PROJECT / "reviewed.zh-CN.tsv"
    for line in path.read_text(encoding="utf-8").splitlines():
        table, key, value = line.split("\t", 2)
        if table not in {"interface", "client_messages", *ENGLISH_FALLBACK_TABLES}:
            raise ValueError(f"Unknown string table: {table}")
        rows = reviewed.setdefault(table, {})
        if key in rows or not value.strip():
            raise ValueError(f"Duplicate key or empty translation: {table}/{key}")
        rows[key] = value
    return reviewed


def displayed_numbers(value, key):
    # A few shipped descriptions accidentally begin with their own internal key.
    value = re.sub(r"^" + re.escape(key) + r"(?=[ \t])", "", value)
    return Counter(REVIEW_NUMBERS.findall(TOKENS.sub(" ", value)))


def translate_table(source, translations, original=None):
    translated = []
    matches = Counter()
    lines = source.decode("utf-8-sig").splitlines(keepends=True)
    original_lines = original.decode("utf-8-sig").splitlines() if original is not None else None
    if original_lines is not None and len(original_lines) != len(lines):
        raise ValueError("Localized table no longer matches the original row count")
    for index, line in enumerate(lines):
        body = line.rstrip("\r\n")
        entry = ENTRY.fullmatch(body)
        selector = None
        if entry and entry[3].strip():
            indexed_key = f"{entry[1]}@{index + 1}"
            selector = indexed_key if indexed_key in translations else entry[1]
        if selector in translations:
            key, spacing, previous = entry.groups()
            value = translations[selector]
            reference = previous
            if original_lines is not None:
                reference_entry = ENTRY.fullmatch(original_lines[index])
                if not reference_entry or reference_entry[1] != key:
                    raise ValueError(f"Localized row does not match the original key: {key}")
                reference = reference_entry[3]
                if displayed_numbers(reference, key) != displayed_numbers(value, key):
                    raise ValueError(f"Numeric values differ for reviewed key {key}")
            if Counter(TOKENS.findall(reference)) != Counter(TOKENS.findall(value)):
                raise ValueError(f"Formatting tokens differ for {key}")
            translated.append(f"{key}{spacing}{value}{line[len(body):]}")
            matches[selector] += 1
        else:
            translated.append(line)

    unresolved = sorted(key for key in translations if matches[key] != 1)
    if unresolved:
        raise ValueError(f"Expected one source entry for each key: {', '.join(unresolved)}")
    bom = BOM_UTF8 if source.startswith(BOM_UTF8) else b""
    return bom + "".join(translated).encode("utf-8"), len(translations)


def apply_generated_table(source, generated):
    if zlib.crc32(source) != generated["crc32"]:
        raise ValueError("Generated translations belong to another source table")
    lines = source.decode("utf-8-sig").splitlines(keepends=True)
    for index, translation in generated["lines"].items():
        index = int(index)
        match = GENERATED_ENTRY.fullmatch(lines[index])
        if not match or "\n" in translation or "\r" in translation:
            raise ValueError(f"Invalid generated table row {index}")
        lines[index] = match[1] + translation + match[3]
    bom = BOM_UTF8 if source.startswith(BOM_UTF8) else b""
    return bom + "".join(lines).encode("utf-8")


def move_item_aliases_to_search(source):
    entries = {
        entry[1]: entry[3]
        for line in source.decode("utf-8-sig").splitlines()
        if (entry := ENTRY.fullmatch(line))
    }
    alias_suffix = re.compile(r"(?<=[\u3400-\u9fff])\s*\(([a-z][a-z0-9 ]*)\)(?=\s*(?:\\n|$))")
    revised = {}
    added = {}
    for key, value in entries.items():
        if not (key.startswith("Item_") and key.endswith("_name")):
            continue
        alias = alias_suffix.search(value)
        if not alias:
            continue
        revised[key] = alias_suffix.sub("", value, count=1)
        search_key = key.removesuffix("_name") + "_search_terms"
        search_terms = entries.get(search_key, "").strip()
        if not search_terms:
            added[search_key] = alias[1]
        elif alias[1] not in {term.strip().casefold() for term in search_terms.split(",")}:
            revised[search_key] = search_terms + "," + alias[1]
    localized, count = translate_table(source, revised)
    return extend_table(localized, added), entries, count + len(added)


def revise_entity_terms(english, chinese):
    # Wording shared by many generated skill descriptions. Require the corresponding
    # mechanic in the source so unrelated names or flavor text stay as authored.
    terms = (
        ("staff of the master", re.compile(r"硕士工作人员|大师之仗"), "大师之杖"),
        ("staff effect", re.compile(r"工作人员影响|职员效应"), "法杖效果"),
        ("movement speed slow", re.compile(r"移动速度慢慢|移动速度缓慢|运动速度慢慢"), "移速降低"),
        ("max health", re.compile(r"马克思健康(?:组织)?|马克斯健康"), "最大生命值"),
        ("magic armor", re.compile(r"魔术盔甲"), "魔法护甲"),
        ("unitwalking", re.compile(r"联合行走|单位步行和步行"), "无视单位碰撞"),
    )
    source_lines = english.decode("utf-8-sig").splitlines()
    translated_lines = chinese.decode("utf-8-sig").splitlines(keepends=True)
    revised = 0
    for index, (source, translated) in enumerate(zip(source_lines, translated_lines, strict=True)):
        entry = ENTRY.fullmatch(source)
        if not entry or not entry[1].startswith(("Ability_", "Item_", "State_")):
            continue
        original = entry[3].lower()
        result = translated
        for keyword, pattern, replacement in terms:
            if keyword in original:
                result = pattern.sub(replacement, result)
        if result != translated:
            translated_lines[index] = result
            revised += 1
    bom = BOM_UTF8 if chinese.startswith(BOM_UTF8) else b""
    return bom + "".join(translated_lines).encode("utf-8"), revised


def update_font_faces(source):
    sizes_changed = 0

    def replace_face(match):
        nonlocal sizes_changed
        opening, body, closing = match.groups()
        if not UI_FONTS.search(opening):
            return match[0]
        medium = []
        regular = []
        for line in body.splitlines():
            entry = re.search(r'<fontmap\b[^>]*\bsize="(\d+)"', line)
            if entry and int(entry[1]) <= 14:
                medium.append(line)
            else:
                regular.append(line)
        sizes_changed += len(medium)
        result = "\n".join([f'<fontface file="/{FONT_RESOURCE}">', *regular, closing])
        if medium:
            result += "\n\t" + "\n".join(
                [f'<fontface file="/{SMALL_FONT_RESOURCE}">', *medium, "\t" + closing]
            )
        return result

    updated = FONT_FACE.sub(replace_face, source)
    if sizes_changed == 0 or UI_FONTS.search(updated):
        raise ValueError("Unexpected HoN font face declarations")
    original = ElementTree.fromstring(source)
    patched = ElementTree.fromstring(updated)
    if Counter(node.attrib["name"] for node in original.iter("fontmap")) != Counter(
        node.attrib["name"] for node in patched.iter("fontmap")
    ):
        raise ValueError("Font map names changed")
    # The compact quick-buy labels reference dyn_6, which the base catalog omits.
    small_map = next(node for node in patched.iter("fontmap") if node.attrib["name"] == "dyn_7")
    quick_buy_map = ElementTree.Element("fontmap", {**small_map.attrib, "name": "dyn_6", "size": "7"})
    face = next(node for node in patched.iter("fontface") if small_map in list(node))
    face.append(quick_buy_map)
    updated = ElementTree.tostring(patched, encoding="unicode", xml_declaration=True)
    return updated.encode("utf-8"), sizes_changed


def build_medium_font(font_path):
    with TTFont(font_path, recalcTimestamp=False) as font:
        if "fvar" not in font or not any(axis.axisTag == "wght" for axis in font["fvar"].axes):
            raise ValueError("Use a variable TrueType font with a wght axis")
        medium = instantiateVariableFont(font, {"wght": 500}, inplace=True)
        result = io.BytesIO()
        medium.save(result)
        return result.getvalue()


def extend_table(source, additions):
    lines = source.decode("utf-8").splitlines()
    original_keys = {entry[1] for line in lines if (entry := ENTRY.fullmatch(line))}
    if original_keys & additions.keys():
        raise ValueError("A new language key collides with a game string key")
    extra = "".join(f"{key}\t{value}\r\n" for key, value in additions.items())
    return source.rstrip(b"\r\n") + b"\r\n\r\n" + extra.encode("utf-8")


def selector_font(source):
    face = (
        f'\t<fontface file="/{SMALL_FONT_RESOURCE}">\n'
        '\t\t<fontmap name="honzh_lang_10" size="10" dynamic_fontsize="true" '
        'baseresolution="768" axis="y" gamma="1.5" outline="0.06h" nohinting="true" />\n'
        '\t</fontface>\n'
    )
    return source.replace("</resourcelist>", face + "</resourcelist>")


def replace_checked(source, old, new, expected, name):
    if source.count(old) != expected:
        raise ValueError(f"Literal mismatch in {name}: {old}")
    return source.replace(old, new)


def register_language(archive):
    regions = read_resource(archive, REGIONS).decode("utf-8")
    regions = replace_checked(
        regions, "return {'en', 'th'}", f"return {{'en', 'th', '{CHINESE}'}}", 2, REGIONS
    )
    regions = replace_checked(
        regions, "'label', 'lang_'..langCode)",
        f"'label', 'lang_'..langCode, 'font', langCode == '{CHINESE}' and 'honzh_lang_10' or 'dyn_10')",
        1, REGIONS,
    )
    regions = replace_checked(
        regions, "SetHostLocale(tostring(value))",
        "local locale = tostring(value)\r\n"
        "\tSetHostLocale(locale)\r\n"
        f"\tif locale == '{CHINESE}' and GetCvarString('host_locale') ~= locale then\r\n"
        "\t\tlocal localeCvar = Cvar.GetCvar('host_locale')\r\n"
        "\t\tCvar.Set(localeCvar, locale)\r\n"
        "\t\tCvar.SetSave(localeCvar, true)\r\n"
        "\tend",
        1, REGIONS,
    )
    template = read_resource(archive, LANG_SELECTOR).decode("utf-8")
    template = replace_checked(template, 'font="dyn_10"', 'font="{font=dyn_10}"', 1, LANG_SELECTOR)
    return {REGIONS: regions.encode("utf-8"), LANG_SELECTOR: template.encode("utf-8")}


def localize_motd_panel(source, english_html, chinese_html):
    marker = '<html ' + english_html + ' width="100%" height="100%" />'
    chinese = '<html ' + chinese_html + ' width="100%" height="100%" />'
    choose = (
        '<panel width="100%" height="100%" noclick="1" '
        f'onloadlua="self:Instantiate(GetCvarString(\'host_locale\') == \'{CHINESE}\' '
        'and \'honzh_motd_zh\' or \'honzh_motd_original\')" />'
    )
    source = replace_checked(source, marker, choose, 1, MOTD_PANEL)
    wrappers = (
        f'\t<template name="honzh_motd_original">{marker}</template>\n'
        f'\t<template name="honzh_motd_zh">{chinese}</template>\n'
    )
    return source.replace('<template name="motd">', wrappers + '\t<template name="motd">')


def localize_marketplace_announcements(archive, label_key):
    labels = {
        "Tommy TwoGun Mobster Bundle": "双枪手汤米帮派套装",
        "TOMMY TWOGUN SET": "双枪手汤米套装",
        "3 STYLES": "三款造型",
        "1 PURCHASE": "一次购齐",
        "PROFILE BUNDLE": "个人资料礼包",
        "PORTAL KEY": "传送匕首特效",
        "BlingKeeper": "镀金守墓人",
        "Safari Klanx": "猎游克兰克斯",
        "Ghostly Bundle": "幽灵套装",
        "LORD PYRO": "炎术领主",
        "GHOSTLY RETURN": "幽灵回归",
        "Spooky Bundle": "惊悚套装",
        "PUMPKIN PARTY PEARL": "南瓜派对珍珠",
        "HAUNTED HOUSE": "鬼屋播报",
        "Slasher Bundle": "杀手套装",
        "Legionnaire: Stalker": "军团战士·追猎者",
        "Lord Salforis: Slasher": "萨尔福里斯领主·杀手",
        "Pandora Riftwalker": "裂隙行者·潘多拉",
        "Pebbles P-800": "巨石 P-800",
        "Bloodaxe Berzerker": "血斧狂战士",
        "Sacrilege Witch Slayer": "亵渎猎巫者",
        "Warforged Chipper": "战铸碎木机",
        "INCLUDES NEW:": "新增内容",
        "WHAT'S NEW:": "新增内容",
        "BOTH": "两件全购",
        "COMPLETE BUNDLE": "完整套装",
        "PREVIEW": "预览",
        "DEMO": "演示",
        "PLAY": "播放",
        "ALREADY OWNED": "已拥有",
        "GET IT NOW": "立即获取",
        "UNAVAILABLE": "暂不可用",
        "OPEN BUNDLE": "打开套装",
        "BUY BUNDLE": "购买套装",
        "BUNDLE ONLY": "仅限套装",
        "PARTIALLY OWNED": "已拥有部分",
        "OWNED": "已拥有",
        "OPEN": "打开",
        "PARTLY OWNED": "已拥有部分",
        "LEGENDARY": "传奇",
        "EPIC": "史诗",
        "RARE": "稀有",
        "UNCOMMON": "罕见",
        "COMMON": "普通",
    }
    keys = "\n".join(
        f"\t[{json.dumps(original)}] = '{label_key(original, translated)}',"
        for original, translated in labels.items()
    )
    savings = label_key("SAVE {percent}%", "省 {percent}%")
    source = read_resource(archive, MARKETPLACE_ANNOUNCEMENTS).decode("utf-8")
    source = replace_checked(
        source,
        "local function SetWidgetText(widget, text)\r\n\tif widget then widget:SetText(text or '') end\r\nend",
        f"local announcementLabels = {{\n{keys}\n}}\n"
        "local function SetWidgetText(widget, text)\n"
        "\tif not widget then return end\n"
        f"\tif type(text) == 'string' and GetCvarString('host_locale') == '{CHINESE}' then\n"
        "\t\tlocal key = announcementLabels[text]\n"
        "\t\tlocal percent = text:match('^SAVE (%d+)%%$')\n"
        "\t\tif key then text = Translate(key)\n"
        f"\t\telseif percent then text = Translate('{savings}', 'percent', percent) end\n"
        "\tend\n"
        "\twidget:SetText(text or '')\n"
        "end",
        1, MARKETPLACE_ANNOUNCEMENTS,
    )
    source = replace_checked(
        source, "w:SetText(rarity:upper())", "SetWidgetText(w, rarity:upper())",
        1, MARKETPLACE_ANNOUNCEMENTS,
    )
    source = replace_checked(
        source, "local hasTitleImage = product.titleImage and product.titleImage ~= ''",
        f"local hasTitleImage = GetCvarString('host_locale') ~= '{CHINESE}' and product.titleImage and product.titleImage ~= ''",
        1, MARKETPLACE_ANNOUNCEMENTS,
    )
    return source.encode("utf-8"), len(labels) + 1


def localize_hero_selection(archive, label_key, entity_names):
    hosted = read_resource(archive, HOSTED_GAMES_SCRIPT).decode("utf-8")
    room_name = label_key("My HoN Server", "我的 HoN 房间")
    hosted = replace_checked(
        hosted, "local defaultGameName = 'My HoN Server'",
        f"local defaultGameName = Translate('{room_name}')", 1, HOSTED_GAMES_SCRIPT,
    )
    for name, chinese in (("Legion", "军团"), ("Hellbourne", "炼狱")):
        key = label_key(name, chinese)
        hosted = replace_checked(
            hosted, f"'label', '{name}')", f"'label', Translate('{key}'))", 1, HOSTED_GAMES_SCRIPT,
        )
    hero_labels = "\n".join(
        f"\t\t[{json.dumps(name[:-5])}] = '{label_key(name[:-5], value)}',"
        for name, value in entity_names.items()
        if name.startswith("Hero_") and name.endswith("_name") and value.strip()
    )
    loop = "local heroesTable = GetHeroesList()"
    hosted = replace_checked(
        hosted, loop, f"{loop}\n\tlocal heroLabels = {{\n{hero_labels}\n\t}}",
        1, HOSTED_GAMES_SCRIPT,
    )
    hosted = replace_checked(
        hosted,
        "dropdown_practice_hero:AddTemplateListItem('combobox_hd_item', hero.name, 'label', hero.name)",
        "local displayName = hero.name\n"
        f"\t\tif GetCvarString('host_locale') == '{CHINESE}' then\n"
        "\t\t\tlocal key = heroLabels[hero.name]\n"
        "\t\t\tif key then displayName = Translate(key) end\n"
        "\t\tend\n"
        "\t\tdropdown_practice_hero:AddTemplateListItem('combobox_hd_item', hero.name, 'label', displayName)",
        1, HOSTED_GAMES_SCRIPT,
    )

    source = read_resource(archive, DRAFT_LOBBY_SCRIPT).decode("utf-8")
    marker = "local function GameModeInfoText()"
    display_modes = {
        "normal": ("Normal", "普通模式"),
        "allpick": ("All Pick", "全英雄选择"),
        "rolepick": ("Role Pick", "定位选择"),
        "singledraft": ("Single Draft", "三选一"),
        "banningpick": ("Banning Pick", "禁选模式"),
        "randomdraft": ("Random Draft", "随机征召"),
        "allrandom": ("All Random", "全随机"),
    }
    modes = "\n".join(
        f"\t['{mode}'] = '{label_key(english, chinese)}',"
        for mode, (english, chinese) in display_modes.items()
    )
    source = replace_checked(
        source, marker,
        f"local lobbyModeLabels = {{\n{modes}\n}}\n\n"
        "local function LocalizedLobbyMode(value)\n"
        f"\tif type(value) ~= 'string' or GetCvarString('host_locale') ~= '{CHINESE}' then return value end\n"
        "\tlocal key = lobbyModeLabels[value:lower():gsub('[%s_%-]', '')]\n"
        "\treturn key and Translate(key) or value\n"
        "end\n\n"
        f"{marker}",
        1, DRAFT_LOBBY_SCRIPT,
    )
    source = replace_checked(
        source, "modeName = TranslateOrNil('general_mode_' .. modeName) or modeName",
        "local localizedMode = LocalizedLobbyMode(modeName)\n"
        "\t\tmodeName = localizedMode ~= modeName and localizedMode or (TranslateOrNil('general_mode_' .. modeName) or modeName)",
        1, DRAFT_LOBBY_SCRIPT,
    )
    source = replace_checked(
        source, "Translate('game_lobby_mode', 'mode', mode)",
        "Translate('game_lobby_mode', 'mode', LocalizedLobbyMode(mode))",
        1, DRAFT_LOBBY_SCRIPT,
    )
    source = replace_checked(
        source, "widget:SetText(Translate('game_lobby_map', 'name', mapName))",
        f"if GetCvarString('host_locale') == '{CHINESE}' and mapName and mapName ~= '' then\n"
        "\t\tmapName = TranslateOrNil('map_' .. mapName:lower()) or mapName\n"
        "\tend\n\twidget:SetText(Translate('game_lobby_map', 'name', mapName))",
        1, DRAFT_LOBBY_SCRIPT,
    )
    return {
        HOSTED_GAMES_SCRIPT: hosted.encode("utf-8"),
        DRAFT_LOBBY_SCRIPT: source.encode("utf-8"),
    }, len(display_modes) + 3


def fix_minimap_fortification(archive):
    source = read_resource(archive, MINIMAP_TEMPLATES).decode("utf-8")
    visibility = 'visible="0" onloadlua="Abilities:RegisterExists(self, 45, \'active\')"'
    frame = 'style="minimap_fortify_btn_frame"'
    source = replace_checked(source, frame, f'{frame} {visibility}', 2, MINIMAP_TEMPLATES)
    button = '<panel name="minimap_button"'
    source = replace_checked(source, button, f'{button} {visibility}', 1, MINIMAP_TEMPLATES)
    return source.encode("utf-8")


def translate_literal_resources(archive, generated_native, entity_names):
    rules = json.loads((PROJECT / "literals.zh-CN.json").read_text(encoding="utf-8"))
    reviewed_literals = json.loads((PROJECT / "reviewed-literals.zh-CN.json").read_text(encoding="utf-8"))
    resources = register_language(archive)
    english = {f"lang_{CHINESE}": "简体中文"}
    chinese = english.copy()
    key_by_pair = {}
    count = 0

    def label_key(original, translated):
        pair = original, translated
        key = key_by_pair.setdefault(pair, f"honzh_ui_{len(key_by_pair) + 1}")
        english[key], chinese[key] = pair
        return key

    for name, replacements in rules.items():
        source = read_resource(archive, name).decode("utf-8")
        for old, new, expected in replacements:
            if name == MOTD_PANEL:
                source = localize_motd_panel(source, old, new)
                count += expected
                continue
            if name == "ui/scripts/shared/options_manager.lua":
                replacement = new.replace("if cvar", f"if GetCvarString('host_locale') == '{CHINESE}' and cvar")
            else:
                if old.startswith("\""):
                    prefix, original, suffix = '"', json.loads(old), '"'
                    translated = json.loads(new)
                elif old.startswith("'"):
                    prefix, original, suffix = "'", old[1:-1], "'"
                    translated = new[1:-1]
                else:
                    prefix, original, suffix = re.fullmatch(r'([^=]+="?)([^"]+)(["}])', old).groups()
                    translated = new[len(prefix):-len(suffix)]
                key = label_key(original, translated)
                if prefix == "'":
                    replacement = f"Translate('{key}')"
                else:
                    replacement = prefix + key + suffix
            source = replace_checked(source, old, replacement, expected, name)
            count += expected
        if name.endswith(".json"):
            json.loads(source)
        resources[name] = source.encode("utf-8")
    options_interface = "ui/options.interface"
    options = resources[options_interface].decode("utf-8")
    # Resolve widgets at interface initialization, as the stock hover callback does.
    options_script = "ui/scripts/shared/options_manager.lua"
    script = resources[options_script].decode("utf-8")
    label_binding = "local tipLabel = GetWidget('option_tip_generic_label')"
    script = replace_checked(
        script, label_binding, label_binding + """
if GetCvarString('host_locale') == 'zh' then
    tipContainer:SetWidth('24h')
end""", 1, options_script,
    )
    resources[options_script] = script.encode("utf-8")
    options = replace_checked(
        options,
        '<label name="option_tip_generic_label" y=".2h" fity="1" style="text_base" wrap="1" content=""/>',
        '<label name="option_tip_generic_label" width="-2h" align="center" '
        'y=".2h" fity="1" fitypadding="1.2h" style="text_base" wrap="1" content=""/>',
        1, options_interface,
    )
    search_key = label_key("Search Options...", "搜索设置…")
    options = replace_checked(
        options, 'onshow="SetFocus(false);"',
        f'onshowlua="self:SetFocus(false); self:SetInputLine(Translate(\'{search_key}\'))"',
        1, options_interface,
    )
    resources[options_interface] = options.encode("utf-8")
    for name, entry in generated_native.items():
        phrases = entry["phrases"]
        if not phrases:
            continue
        original = read_resource(archive, name, entry["crc32"])
        source = resources.get(name, original).decode("utf-8")

        def replace_label(match):
            nonlocal count
            label = match[2]
            if label not in phrases:
                return match[0]
            count += 1
            return match[1] + label_key(label, reviewed_literals.get(label, phrases[label])) + match[3]

        resources[name] = NATIVE_LABEL.sub(replace_label, source).encode("utf-8")
    lobby = read_resource(archive, LOBBY_SCRIPT).decode("utf-8")
    tabs = {
        "Matchmaking": label_key("Matchmaking", "匹配对局"),
        "Custom Games": label_key("Custom Games", "自定义游戏"),
    }
    label_map = ", ".join(f"['{title}'] = '{key}'" for title, key in tabs.items())
    lobby = replace_checked(
        lobby, "tabContainer:InstantiateAndReturn('global_tab_button',",
        f"local labelKey = GetCvarString('host_locale') == '{CHINESE}' and ({{{label_map}}})[tab.label]\n"
        "\t\ttabContainer:InstantiateAndReturn('global_tab_button',",
        1, LOBBY_SCRIPT,
    )
    lobby = replace_checked(lobby, "'label', tab.label,", "'label', labelKey and Translate(labelKey) or tab.label,",
                            1, LOBBY_SCRIPT)
    resources[LOBBY_SCRIPT] = lobby.encode("utf-8")

    matchmaking = read_resource(archive, MATCHMAKING_SCRIPT).decode("utf-8")
    matchmaking_labels = {
        "Role Pick": "定位选择",
        "Single Draft": "三选一",
        "Banning Pick": "禁选模式",
        "None": "无",
        "Normal": "正常",
        "All players": "所有玩家",
        "Mixed pool": "混合匹配池",
        "High-PP pool": "高处罚积分匹配池",
        "High-PP only": "仅匹配高处罚积分玩家",
    }
    labels = "\n".join(
        f"\t['{title}'] = '{label_key(title, translated)}',"
        for title, translated in matchmaking_labels.items()
    )
    matchmaking = replace_checked(
        matchmaking,
        "Matchmaking = _G['Matchmaking'] or {}",
        "Matchmaking = _G['Matchmaking'] or {}\n\n"
        f"local matchmakingText = {{\n{labels}\n}}\n"
        "local function LocalizeMatchmakingText(text)\n"
        f"\tlocal key = GetCvarString('host_locale') == '{CHINESE}' and matchmakingText[text]\n"
        "\treturn key and Translate(key) or text\n"
        "end",
        1, MATCHMAKING_SCRIPT,
    )
    for text, occurrences in (
        ("modeData.modeName", 2),
        ("SetDelay(tier.queueDelay)", 1),
        ("tier.matchedWith", 1),
        ("SetRolePriority(tier.blockTopRoles)", 1),
    ):
        matchmaking = replace_checked(
            matchmaking, f":SetText({text})", f":SetText(LocalizeMatchmakingText({text}))",
            occurrences, MATCHMAKING_SCRIPT,
        )
    resources[MATCHMAKING_SCRIPT] = matchmaking.encode("utf-8")
    templates = resources.get(MATCHMAKING_TEMPLATES) or read_resource(archive, MATCHMAKING_TEMPLATES)
    fast_queue = label_key("FAST QUEUE", "快速匹配")
    resources[MATCHMAKING_TEMPLATES] = replace_checked(
        templates.decode("utf-8"), 'label="FAST QUEUE"', f'label="{fast_queue}"', 1,
        MATCHMAKING_TEMPLATES,
    ).encode("utf-8")
    count += len(tabs) + len(matchmaking_labels) + 1
    # Only localize standard section names, since community guides can supply custom headings.
    guide_headers = {
        "Starting Items": "出门装",
        "Initial Buys": "前期装备",
        "Early Game Items": "前期装备",
        "Laning Items": "对线装备",
        "Core Items": "核心装备",
        "Luxury Items": "后期装备",
        "Situational Items": "备选装备",
        "Essential Items": "必备装备",
        "Offensive Items": "进攻装备",
        "Defensive Items": "防御装备",
    }
    headers = "\n".join(
        f"\t\t\t['{original}'] = '{label_key(original, translated)}',"
        for original, translated in guide_headers.items()
    )
    guide_source = read_resource(archive, SHOP_GUIDES).decode("utf-8")
    guide_titles = {
        "Let them Burn": "让他们燃烧",
        "MGMprime's Carry Pyromancer": "MGMprime 的核心炎术士",
        "Pyro MW - Boxxy": "炎术士中路大战 - Boxxy",
        "Pyro Carry by ?": "核心炎术士 · ？",
        "Absenthia's Carry Berzerker": "Absenthia 的核心狂战士",
        "WYG's Guide to Core Berzerker": "WYG 的核心狂战士指南",
        "Berzerker by ?": "狂战士 · ？",
        "Monster Tanky Prisoner": "耐打的怪物囚徒",
        "TECHNO's Berzerker": "TECHNO 的狂战士",
        "Unknown": "未知指南",
    }
    title_keys = "\n".join(
        f"\t[{json.dumps(original)}] = '{label_key(original, translated)}',"
        for original, translated in guide_titles.items()
    )
    ellipsis = "local function ApplyGuideNameEllipsis(label, parentPanel, text, widthOffset)"
    guide_source = replace_checked(
        guide_source, ellipsis,
        f"local localizedGuideTitles = {{\n{title_keys}\n}}\n\n"
        "local function PlainGuideTitle(title)\n"
        "\tlocal plain = title:gsub('%^!?#%x%x%x%x%x%x', ''):gsub('%^!%a', '')\n"
        "\tplain = plain:gsub('%^%d%d%d', ''):gsub('%^[a-zA-Z!*;]', '')\n"
        "\treturn plain:gsub('%s+', ' '):match('^%s*(.-)%s*$')\n"
        "end\n\n"
        "local function DisplayGuideTitle(title, author)\n"
        f"\tif type(title) ~= 'string' or GetCvarString('host_locale') ~= '{CHINESE}' then return title end\n"
        "\tlocal plainTitle = PlainGuideTitle(title):gsub('’', \"'\"):gsub('â€™', \"'\")\n"
        "\tlocal key = localizedGuideTitles[plainTitle]\n"
        "\tif not key then key = localizedGuideTitles[plainTitle:match('^[%W%d]*(.-%?)[%W%d]*$')] end\n"
        "\tif not key and plainTitle:match('^Absenthia%W+s Carry Berzerker%W*$') then\n"
        "\t\tkey = localizedGuideTitles[\"Absenthia's Carry Berzerker\"]\n\tend\n"
        "\tif not key and author == 'lazyloafs' and plainTitle:find('Monster Tanky Prisoner', 1, true) then\n"
        "\t\tkey = localizedGuideTitles['Monster Tanky Prisoner']\n\tend\n"
        "\tif not key and author == 'TECHNO' and plainTitle:find('Berzerker', 1, true) then\n"
        "\t\tkey = localizedGuideTitles[\"TECHNO's Berzerker\"]\n\tend\n"
        "\tif not key then return title end\n"
        "\tlocal color = title:match('^(%^[a-zA-Z])') or ''\n"
        "\treturn color .. Translate(key) .. (color ~= '' and '^*' or '')\n"
        "end\n\n"
        "local function FitGuideListText(label, text, font, width)\n"
        "\tif width <= 0 then return end\n"
        "\tlabel:SetWidth(width)\n"
        "\tlocal plain = PlainGuideTitle(text)\n"
        "\tif GetStringWidth(font, plain) <= width then return end\n"
        "\tlocal last = #plain\n"
        "\trepeat\n"
        "\t\tlast = last - 1\n"
        "\t\tlocal nextByte = string.byte(plain, last + 1)\n"
        "\t\twhile nextByte and nextByte >= 128 and nextByte < 192 do\n"
        "\t\t\tlast = last - 1\n"
        "\t\t\tnextByte = string.byte(plain, last + 1)\n"
        "\t\tend\n"
        "\t\ttext = string.sub(plain, 1, last) .. '…'\n"
        "\tuntil last <= 0 or GetStringWidth(font, text) <= width\n"
        "\tlabel:SetText(text)\n"
        "end\n\n"
        "local function ApplyGuideNameEllipsis(label, parentPanel, text, widthOffset, author)\n"
        "\ttext = DisplayGuideTitle(text, author)",
        1, SHOP_GUIDES,
    )
    guide_source = replace_checked(
        guide_source, "label:SetText(strsub(text, 1, targetLength - 3) .. '...')",
        "local last = targetLength - 3\n"
        "\t\t\tlocal nextByte = string.byte(text, last + 1)\n"
        "\t\t\twhile nextByte and nextByte >= 128 and nextByte < 192 do\n"
        "\t\t\t\tlast = last - 1\n"
        "\t\t\t\tnextByte = string.byte(text, last + 1)\n"
        "\t\t\tend\n"
        "\t\t\tlabel:SetText(strsub(text, 1, last) .. '...')",
        1, SHOP_GUIDES,
    )
    for old, new, occurrences in (
        ("guideNameRoot, guideName, buttonsWidth)",
         "guideNameRoot, guideName, buttonsWidth, ShopHD.equippedGuide.author)", 1),
        ("guideNameRoot, guideName, 0)",
         "guideNameRoot, guideName, 0, ShopHD.equippedGuide.author)", 1),
        ("guideNameRoot, guide.guideName or '')",
         "guideNameRoot, guide.guideName or '', nil, guide.author)", 1),
        ("'guideName', guide.guideName or 'Unknown',",
         "'guideName', DisplayGuideTitle(guide.guideName or 'Unknown', guide.author),", 1),
        ("ShopHD.guideEquippedName:SetText(guide.guideName or 'Unknown')",
         "ShopHD.guideEquippedName:SetText(DisplayGuideTitle(guide.guideName or 'Unknown', guide.author))", 1),
        ("local label = (guide.guideName or 'Unknown') ..",
         "local label = DisplayGuideTitle(guide.guideName or 'Unknown', guide.author) ..", 2),
    ):
        guide_source = replace_checked(guide_source, old, new, occurrences, SHOP_GUIDES)
    updated_widget = "local updatedWidget = ShopHD:GetWidget(instanceName..'_updated_'..index)"
    guide_source = replace_checked(
        guide_source, updated_widget,
        f"{updated_widget}\n"
        f"\tif GetCvarString('host_locale') == '{CHINESE}' then\n"
        "\t\tlocal metadataWidth = math.max(versionWidget:GetParent():GetWidth(), updatedWidget:GetParent():GetWidth())\n"
        "\t\tlocal width = nameWidget:GetParent():GetWidth() - math.max(metadataWidth, nameWidget:GetXFromString('9h'))\n"
        "\t\twidth = width - nameWidget:GetXFromString('1h')\n"
        "\t\tFitGuideListText(nameWidget, DisplayGuideTitle(guide.guideName or 'Unknown', guide.author), 'dyn_bold_11', width)\n"
        "\t\tFitGuideListText(authorWidget, guide.author or '-', 'dyn_10', width)\n"
        "\tend",
        1, SHOP_GUIDES,
    )
    guide_source = replace_checked(
        guide_source,
        "ShopHD:GetWidget(widgetId):SetText(category.name)",
        "local header = category.name\n"
        f"\t\tif GetCvarString('host_locale') == '{CHINESE}' then\n"
        f"\t\t\tlocal localized = ({{\n{headers}\n\t\t\t}})[header]\n"
        "\t\t\tif localized then header = Translate(localized) end\n"
        "\t\tend\n"
        "\t\tShopHD:GetWidget(widgetId):SetText(header)",
        1,
        SHOP_GUIDES,
    )
    resources[SHOP_GUIDES] = guide_source.encode("utf-8")
    count += len(guide_headers) + len(guide_titles)

    test_suite = read_resource(archive, TEST_SUITE_SCRIPT).decode("utf-8")
    practice_names = {
        "Gadget_MonkeyKing_Ability1": "幻影冲刺效果",
        "Building_Collider_Cylinder": "圆柱碰撞体",
        "Building_Collider_Wall": "墙壁碰撞体",
        "Building_Collider_Wall_Small": "小型墙壁碰撞体",
        "Building_Collider_Wall_Team": "阵营墙壁碰撞体",
        "Building_FieldTest_MainBase": "测试用主基地",
        "Building_HellbourneMeleeBarracks_FieldTest": "测试用炼狱近战兵营",
        "Building_HellbournePit_Attack": "炼狱深坑攻击效果",
        "Building_HellbourneRangedBarracks_FieldTest": "测试用炼狱远程兵营",
    }
    mapped = ", ".join(f'{key} = "{value}"' for key, value in practice_names.items())
    test_suite = replace_checked(
        test_suite, "local function BuildEntityCache()",
        f"local practiceNames = {{{mapped}}}\nlocal function BuildEntityCache()", 1, TEST_SUITE_SCRIPT,
    )
    test_suite = replace_checked(
        test_suite, "['displayName'] = GetUnitDisplayName(entity, true),",
        "['displayName'] = (GetCvarString('host_locale') == 'zh' and practiceNames[entity]) "
        "or GetUnitDisplayName(entity, true),", 1, TEST_SUITE_SCRIPT,
    )
    charged_hammer = label_key("Charged Hammer", "充能战锤")
    test_suite = replace_checked(
        test_suite,
        "table.insert(TestSuite.itemCache, {",
        "local displayName = GetEntityDisplayName(item)\n"
        "\t\tif item == 'Item_ChargedHammer' and (Empty(displayName) or displayName == item) "
        f"and GetCvarString('host_locale') == '{CHINESE}' then\n"
        f"\t\t\tdisplayName = Translate('{charged_hammer}')\n"
        "\t\tend\n"
        "\t\ttable.insert(TestSuite.itemCache, {",
        1, TEST_SUITE_SCRIPT,
    )
    test_suite = replace_checked(
        test_suite, "['displayName'] = GetEntityDisplayName(item),", "['displayName'] = displayName,",
        1, TEST_SUITE_SCRIPT,
    )
    count += 1
    before_items, signature, item_list_onward = test_suite.partition("function TestSuite.PopulateBasicItemList(searchString)")
    if not signature:
        raise ValueError(f"Item list function missing from {TEST_SUITE_SCRIPT}")
    item_list_onward = replace_checked(
        item_list_onward,
        "listBox:AddTemplateListItem('test_suite_listitem_entity', v.name, 'font', 'dyn_12', 'content', name, 'icon', v.icon)",
        r"name = name:gsub('\\[nr]', ' '):gsub('[\r\n]+', ' ')" + "\n"
        "\t\tlistBox:AddTemplateListItem('honzh_test_suite_item_row', v.name, 'content', name, 'icon', v.icon)",
        1, TEST_SUITE_SCRIPT,
    )
    resources[TEST_SUITE_SCRIPT] = (before_items + signature + item_list_onward).encode("utf-8")

    test_templates = read_resource(archive, TEST_SUITE_TEMPLATES).decode("utf-8")
    combobox = '<template name="test_suite_combobox_state" >'
    test_templates = replace_checked(
        test_templates, combobox,
        '<template name="honzh_test_suite_item_row">\n'
        '\t\t<panel width="100%" height="100%" clip="1" noclick="1">\n'
        '\t\t\t<image x="10@" width="80@" height="80%" valign="center" texture="{icon=$invis}" />\n'
        '\t\t\t<label font="dyn_12" x="110@" width="-110@" height="100%" color="white" shadow="1" '
        'textvalign="center" wrap="0" content="{content=}" />\n'
        '\t\t</panel>\n'
        '\t</template>\n\n'
        f'\t{combobox}',
        1, TEST_SUITE_TEMPLATES,
    )
    resources[TEST_SUITE_TEMPLATES] = test_templates.encode("utf-8")
    resources[MINIMAP_TEMPLATES] = fix_minimap_fortification(archive)
    resources[MARKETPLACE_ANNOUNCEMENTS], announcement_count = localize_marketplace_announcements(archive, label_key)
    count += announcement_count
    hero_selection, hero_selection_count = localize_hero_selection(archive, label_key, entity_names)
    resources.update(hero_selection)
    count += hero_selection_count
    return resources, english, chinese, count


def read_reviewed_web_text():
    reviewed = {}
    for line in (PROJECT / "reviewed-web.zh-CN.tsv").read_text(encoding="utf-8").splitlines():
        offset, english, chinese = line.split("\t", 2)
        start = int(offset)
        if start in reviewed:
            raise ValueError(f"Duplicate reviewed browser text offset: {start}")
        reviewed[start] = (english, chinese)
    return reviewed


def localize_web_text(source, web):
    # Acorn offsets count UTF-16 code units, including both halves of emoji.
    encoded = source.encode("utf-16le")
    reviewed = read_reviewed_web_text()
    occurrences = {start: (stop, text) for start, stop, text in web["occurrences"]}
    if len(occurrences) != len(web["occurrences"]):
        raise ValueError("Duplicate generated browser text offset")
    for start, (english, translation) in reviewed.items():
        stop = start + len(english.encode("utf-16le")) // 2 + 2
        if start in occurrences and occurrences[start][0] != stop:
            raise ValueError(f"Reviewed browser text length differs at {start}")
        occurrences[start] = (stop, translation)
    pieces = []
    end = 0
    for start, (stop, translation) in sorted(occurrences.items()):
        original = encoded[start * 2:stop * 2].decode("utf-16le")
        if original in ('"Patch "', "'Patch '"):
            continue
        if start < end or original[0] not in ("'", '"') or original[-1] != original[0]:
            raise ValueError("Unexpected browser text offset")
        if start in reviewed:
            english, _ = reviewed.pop(start)
            if original[1:-1] != english:
                raise ValueError(f"Reviewed browser text differs from game files at {start}")
        pieces.append(encoded[end * 2:start * 2].decode("utf-16le"))
        localized = json.dumps(translation, ensure_ascii=False)
        pieces.append(f"(honZhActive()?{localized}:{original})")
        end = stop
    pieces.append(encoded[end * 2:].decode("utf-16le"))
    if reviewed:
        raise ValueError(f"Reviewed browser offsets are absent: {sorted(reviewed)}")
    return "".join(pieces)


def localize_draft_vanity(source, english_entities, entity_names):
    hero_names = {
        entry[3]: entity_names[entry[1]]
        for line in english_entities.decode("utf-8-sig").splitlines()
        if (entry := ENTRY.fullmatch(line)) and entry[1].startswith("Hero_")
        and entry[1].endswith("_name") and entry[1] in entity_names and entry[3].strip()
    }
    hero_names.update({
        "Bloodaxe Berzerker": "血斧狂战士",
        "Brimstone Pyromancer": "硫火炎术士",
        "Lord Pyro": "烈焰领主",
        "Caldavar": "卡迪瓦尔森林",
        "MidWars": "中路大战",
    })
    marker = 'const Zs={announcers:'
    source = replace_checked(
        source, marker,
        f'const honZhDraftNames=new Map(Object.entries({json.dumps(hero_names, ensure_ascii=False)}));'
        'function honZhDraftName(name){return honZhActive()?(honZhDraftNames.get(name)??name):name}' + marker,
        1, NEWS_JS,
    )
    for old, new in (
        ('className:"match-stats-match-map text-md",children:t.mapName',
         'className:"match-stats-match-map text-md",children:honZhDraftName(t.mapName)'),
        ('className:"lobby-customization-content",children:',
         'className:"lobby-customization-content",style:honZhActive()?{'
         'zoom:Math.min(1,window.innerWidth/1068,window.innerHeight/768)}:void 0,children:'),
        ('children:ce?.product.name||(y===""?z:"")||" "',
         'children:honZhDraftName(ce?.product.name||(y===""?z:"")||" ")'),
        ('class:"carousel__slide-name text-primary text-center",style:_!=null?{color:_}:void 0,children:y.name',
         'class:"carousel__slide-name text-primary text-center",style:_!=null?{color:_}:void 0,children:honZhDraftName(y.name)'),
        ('children:e("img",{src:"/assets/vanity/equipped-overlay.png",alt:(honZhActive()?"已装备":"Equipped")})',
         'children:honZhActive()?e("span",{style:{background:"#174820",color:"#a4f6ad",padding:"2px 8px",'
         'borderRadius:"4px",whiteSpace:"nowrap",fontWeight:600},children:"✓ 已装备"}):'
         'e("img",{src:"/assets/vanity/equipped-overlay.png",alt:"Equipped"})'),
    ):
        source = replace_checked(source, old, new, 1, NEWS_JS)
    return source


def translate_news(archive, web, english_entities, entity_names):
    source = read_resource(archive, NEWS_JS, web["crc32"]).decode("utf-8")
    source = localize_web_text(source, web)
    source = localize_draft_vanity(source, english_entities, entity_names)
    news = read_translations("news.zh-CN.tsv")
    entries = re.compile(r'(version:"([^"]+)",date:)("[^"]+"),subtitle:("(?:\\.|[^"\\])*")(?=,imageUrl:)')
    translated_versions = set()

    def replace_card(match):
        prefix, version = match.group(1, 2)
        if version not in news:
            return match[0]
        if version in translated_versions:
            raise ValueError(f"Duplicate patch news card: {version}")
        translated_versions.add(version)
        date, summary = news[version].split("\t", 1)
        if not re.fullmatch(r"\d{4}年\d{1,2}月\d{1,2}日", date):
            raise ValueError(f"Invalid news date for {version}")
        date_zh = json.dumps(date, ensure_ascii=False)
        summary_zh = json.dumps(summary, ensure_ascii=False)
        return f"{prefix}{match[3]},dateZh:{date_zh},subtitle:{match[4]},subtitleZh:{summary_zh}"

    updated = entries.sub(replace_card, source)
    if translated_versions != news.keys():
        raise ValueError("News translations do not match the installed cards")
    old_title = 'children:["Patch ",n.version]'
    if updated.count(old_title) != 1:
        raise ValueError("Unexpected patch news card title")
    updated = updated.replace(old_title, 'children:honZhActive()?[n.version," 版本更新"]:["Patch ",n.version]')
    updated = updated.replace('className:"patch-notes-card-date",children:n.date',
                              'className:"patch-notes-card-date",children:honZhActive()?n.dateZh:n.date')
    updated = updated.replace('className:"patch-notes-card-desc",children:n.subtitle',
                              'className:"patch-notes-card-desc",children:honZhActive()?n.subtitleZh:n.subtitle')
    updated = (
        f'function honZhActive(){{return (globalThis.Engine?.GetLanguage?.()??"").toLowerCase()==="{CHINESE}";}}\n'
        + updated
    )
    return updated.encode("utf-8"), len(news)


def translate_motd(motd_zip):
    if motd_zip:
        data = motd_zip.read_bytes()
    else:
        request = Request(MOTD_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(request, timeout=15) as response:
            data = response.read(1024 * 1024)
    if hashlib.sha256(data).hexdigest() != MOTD_SHA256:
        raise ValueError("The official daily news bundle changed; review it before rebuilding")

    items = {key: value.split("\t", 1) for key, value in
             read_translations("motd.zh-CN.tsv").items()}
    with zipfile.ZipFile(io.BytesIO(data)) as remote:
        html = remote.read("index.html").decode("utf-8")
        js = remote.read("index.js").decode("utf-8")
        css = remote.read("assets/index.css")
    ui_labels = {
        "Message of the Day": "每日公告",
        "Latest Updates": "最新动态",
        "Quick Links": "快捷链接",
        "Refresh": "刷新",
        "No news right now": "暂无公告",
        "Check back soon for the latest patches, events, and updates.": "有新的版本、活动或更新时，会在这里显示。",
        "Retry": "重试",
        "Website": "官网",
        "Support": "客服支持",
        "Get help": "获取帮助",
        "Join the community": "加入社区",
        "Couldn't load news": "无法加载公告",
        "We couldn't reach the news service. Check your connection and try again.": "无法连接公告服务。请检查网络后重试。",
    }
    for english, chinese in ui_labels.items():
        js = js.replace(json.dumps(english), json.dumps(chinese, ensure_ascii=False))
    hook = "i.map(tt)"
    if js.count(hook) != 1:
        raise ValueError("Unexpected daily news data mapping")
    js = js.replace(hook, "i.map(item => honTranslateMotd(tt(item)))")
    js = js.replace('${ct[t.getUTCMonth()]??""} ${t.getUTCDate()}',
                    '${t.getUTCMonth()+1}月${t.getUTCDate()}日')
    localizer = (PROJECT / "motd-localize.js").read_text(encoding="utf-8")
    js = "const honMotdTranslations = " + json.dumps(items, ensure_ascii=False) + ";\n" + localizer + "\n" + js
    root = "preact-remote/dist/"
    return {
        root + "index.html": html.replace('lang="en"', 'lang="zh-CN"').encode("utf-8"),
        root + "index.js": js.encode("utf-8"),
        root + "assets/index.css": css + b'\n.motd-body{font-weight:500}\n',
    }, len(items)


def build(font_path, motd_zip, game_archive):
    generated = json.loads((PROJECT / "strings.generated.zh-CN.json").read_text(encoding="utf-8"))
    surfaces = json.loads((PROJECT / "surfaces.generated.zh-CN.json").read_text(encoding="utf-8"))
    reviewed = read_reviewed_translations()
    with zipfile.ZipFile(game_archive) as base:
        english_base = read_resource(base, BASE_TABLE)
        interface, count = translate_table(
            apply_generated_table(english_base, generated["interface"]),
            read_translations("interface.zh-CN.tsv", "settings.zh-CN.tsv"),
        )
        chat_name = "stringtables/client_messages_en.str"
        chat, chat_count = translate_table(
            apply_generated_table(read_resource(base, chat_name), generated["client_messages"]),
            read_translations("chat.zh-CN.tsv"),
        )
        localized_tables = {
            f"stringtables/{name}_{CHINESE}.str": apply_generated_table(
                read_resource(base, f"stringtables/{name}_en.str"), generated[name]
            )
            for name in ENGLISH_FALLBACK_TABLES
        }
        entities_name = f"stringtables/entities_{CHINESE}.str"
        english_entities = read_resource(base, "stringtables/entities_en.str")
        entities, terminology_count = revise_entity_terms(english_entities, localized_tables[entities_name])
        localized_tables[entities_name], entities_count = translate_table(
            entities, read_translations("entities.zh-CN.tsv"), english_entities
        )
        localized_tables[f"stringtables/interface_{CHINESE}.str"] = interface
        localized_tables[f"stringtables/client_messages_{CHINESE}.str"] = chat
        reviewed_count = 0
        for name, translations in reviewed.items():
            chinese_name = f"stringtables/{name}_{CHINESE}.str"
            original = read_resource(base, f"stringtables/{name}_en.str")
            localized_tables[chinese_name], translated_count = translate_table(
                localized_tables[chinese_name], translations, original
            )
            reviewed_count += translated_count
        localized_tables[entities_name], entity_names, alias_count = move_item_aliases_to_search(
            localized_tables[entities_name]
        )
        interface = localized_tables.pop(f"stringtables/interface_{CHINESE}.str")
        font_base = read_resource(base, BASE_RESOURCES).decode("utf-8")
        fonts, sizes_changed = update_font_faces(font_base)
        thai_fonts = read_resource(base, "core_th.resources").decode("utf-8")
        thai_table = read_resource(base, "stringtables/interface_th.str")
        literals, english_keys, chinese_keys, literal_count = translate_literal_resources(
            base, surfaces["native"], entity_names
        )
        news, news_count = translate_news(base, surfaces["web"], english_entities, entity_names)
    motd, motd_count = translate_motd(motd_zip)
    medium_font = build_medium_font(font_path)

    with NamedTemporaryFile(dir=PROJECT, delete=False) as temporary:
        temp_path = Path(temporary.name)
    output = PROJECT / "resources0.jz"
    try:
        with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_STORED) as patch:
            patch.writestr(BASE_TABLE, extend_table(english_base, english_keys))
            patch.writestr("stringtables/interface_th.str", extend_table(thai_table, english_keys))
            patch.writestr(f"stringtables/interface_{CHINESE}.str", extend_table(interface, chinese_keys))
            for name, content in localized_tables.items():
                patch.writestr(name, content)
            patch.writestr(BASE_RESOURCES, selector_font(font_base).encode("utf-8"))
            patch.writestr("core_th.resources", selector_font(thai_fonts).encode("utf-8"))
            patch.writestr(f"core_{CHINESE}.resources", selector_font(fonts.decode("utf-8")).encode("utf-8"))
            for name, content in literals.items():
                patch.writestr(name, content)
            patch.writestr(NEWS_JS, news)
            for name, content in motd.items():
                patch.writestr(name, content)
            patch.write(font_path, FONT_RESOURCE)
            patch.writestr(SMALL_FONT_RESOURCE, medium_font)
        with zipfile.ZipFile(temp_path) as patch:
            corrupt = patch.testzip()
            if corrupt:
                raise ValueError(f"Generated ZIP failed its integrity check: {corrupt}")
        temp_path.replace(output)
    finally:
        temp_path.unlink(missing_ok=True)
    generated_count = sum(len(table["lines"]) for table in generated.values())
    print(f"Built {output}: {count + chat_count + entities_count + generated_count + reviewed_count + alias_count} string entries, "
          f"{reviewed_count} reviewed overrides, {terminology_count} terminology revisions, {literal_count} UI literals, "
          f"{len(surfaces['web']['occurrences'])} browser text occurrences, "
          f"{news_count} patch cards, {motd_count} daily news entries, "
          f"{sizes_changed} medium-weight font maps.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--font",
        type=Path,
        default=Path(os.environ["WINDIR"]) / "Fonts" / "NotoSansSC-VF.ttf",
        help="path to a local Simplified Chinese variable TrueType font",
    )
    parser.add_argument("--motd-zip", type=Path, help="local copy of the official daily news ZIP")
    parser.add_argument(
        "--game-archive",
        type=Path,
        default=PROJECT.parent / "heroes of newerth" / "resources0.jz",
        help="path to resources0.jz from the installed game",
    )
    arguments = parser.parse_args()
    if not arguments.game_archive.is_file():
        parser.error("pass --game-archive with the installed game's resources0.jz")
    build(arguments.font, arguments.motd_zip, arguments.game_archive)

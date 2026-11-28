# /// script
# requires-python = ">=3.12"
# dependencies = ["fonttools==4.69.1"]
# ///
"""Compare the installed Chinese pack against the current game and the supplied reference."""

import argparse
from collections import Counter
import csv
from pathlib import Path
import re
from zipfile import ZipFile

from build import (
    BASE_TABLE,
    ENGLISH_FALLBACK_TABLES,
    ENTRY,
    PROJECT,
    TOKENS,
    displayed_numbers,
    read_resource,
    read_reviewed_translations,
)


TABLES = ("interface", "client_messages", *ENGLISH_FALLBACK_TABLES)
HAN = re.compile(r"[\u3400-\u9fff]")
LATIN = re.compile(r"[A-Za-z]")
RISK_TERMS = re.compile(
    r"硕士工作人员|冷却效应|游戏机游戏|撞击撞击|重复效应|出产卵|中产卵|"
    r"魔术盔甲|马克思健康|生命生命|造成健康损害|收到一个阴影|联合行走|移动速度慢慢|"
    r"降温速度|接通频道|补贴费用|自由起诉|能量收费|虚拟现实公司"
)
TECHNICAL_SUFFIX = ("_search_terms", "_shop_categories")
ITEM_SEARCH_ALIAS = re.compile(r"[a-z][a-z0-9 ]*")
FILE_PATH = re.compile(r"(?:https?://\S+|[^ ]+\.(?:tga|png|dds|ogg|wav|lua|cfg))$", re.I)
CHAT_ARGUMENTS = re.compile(r"<[^<>]+>")
REVIEWED_NUMBER_FORMATS = {
    "genera_date_format_months",  # The 12 month abbreviations are rendered as numeric months.
    "options_label_supersample_factor_tip",  # Four, nine, and sixteen are rendered as digits.
}


def key_value(line):
    match = ENTRY.fullmatch(line)
    if match is None or line.startswith("//"):
        return None
    return match[1], match[3].strip()


def lines(content):
    return content.decode("utf-8-sig").splitlines()


def compare(base, patch, reference):
    issues = []
    summaries = {}
    reviewed = read_reviewed_translations()
    for table in TABLES:
        english_name = f"stringtables/{table}_en.str"
        original_bytes = read_resource(base, english_name)
        if english_name == BASE_TABLE:
            if not patch.read(english_name).startswith(original_bytes):
                raise ValueError("English interface text was modified")
        elif english_name in patch.namelist():
            raise ValueError(f"Patch overwrites original English table: {english_name}")

        original = lines(original_bytes)
        chinese = lines(patch.read(f"stringtables/{table}_zh.str"))
        if len(chinese) < len(original):
            raise ValueError(f"Truncated table: {table}")
        old = dict(filter(None, map(key_value, lines(reference.read(english_name)))))
        counts = Counter()
        for index, (english_line, chinese_line) in enumerate(zip(original, chinese), 1):
            english_entry = key_value(english_line)
            chinese_entry = key_value(chinese_line)
            if english_entry is None:
                if chinese_line != english_line:
                    raise ValueError(f"Unexpected edit outside a string row: {table}:{index}")
                continue
            key, source = english_entry
            if chinese_entry is None or chinese_entry[0] != key:
                raise ValueError(f"String key or ordering changed: {table}:{index}:{key}")
            translated = chinese_entry[1]
            counts["rows"] += 1
            table_reviews = reviewed.get(table, {})
            expected = table_reviews.get(f"{key}@{index}", table_reviews.get(key))
            if source and expected is not None:
                if translated != expected:
                    raise ValueError(f"Reviewed value missing from package: {table}/{key}")
                counts["reviewed"] += 1

            if key.startswith('Item_') and key.endswith(TECHNICAL_SUFFIX):
                if translated != source:
                    added_alias = translated.removeprefix(source + ",")
                    if not (table == "entities" and key.startswith("Item_") and key.endswith("_search_terms")
                            and added_alias != translated and ITEM_SEARCH_ALIAS.fullmatch(added_alias)):
                        raise ValueError(f"Technical value changed: {table}/{key}")
                counts["technical"] += 1
                continue
            if key.startswith("chat_command_") and source != translated:
                source_command = re.search(r"/[a-z]+", source)
                if source_command and (
                    source_command[0] not in translated
                    or Counter(CHAT_ARGUMENTS.findall(source)) != Counter(CHAT_ARGUMENTS.findall(translated))
                ):
                    raise ValueError(f"Chat command or syntax changed: {key}")
            if not source:
                continue
            if HAN.search(translated):
                counts["chinese"] += 1
                if translated == old.get(key):
                    counts["reference"] += 1
            if Counter(TOKENS.findall(source)) != Counter(TOKENS.findall(translated)):
                issues.append((table, index, key, "format", source, translated))
            source_numbers = displayed_numbers(source, key)
            translated_numbers = displayed_numbers(translated, key)
            if source_numbers != translated_numbers and key not in REVIEWED_NUMBER_FORMATS:
                issues.append((table, index, key, "number", source, translated))
            if RISK_TERMS.search(translated):
                issues.append((table, index, key, "wording", source, translated))
            if not HAN.search(translated) and not FILE_PATH.fullmatch(source):
                if LATIN.search(TOKENS.sub("", source)):
                    kind = "command" if key.startswith("chat_command_") else "english"
                    issues.append((table, index, key, kind, source, translated))
                    counts[kind] += 1
        summaries[table] = counts
    return summaries, issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="path to HONCN 0.12.6.honmod")
    parser.add_argument("--report", type=Path, help="optional TSV for flagged rows")
    args = parser.parse_args()

    with (
        ZipFile(PROJECT.parent / "heroes of newerth" / "resources0.jz") as base,
        ZipFile(PROJECT / "resources0.jz") as patch,
        ZipFile(args.reference) as reference,
    ):
        if corrupt := patch.testzip():
            raise ValueError(f"Corrupt patch entry: {corrupt}")
        summaries, issues = compare(base, patch, reference)
    for table, counts in summaries.items():
        print(table, dict(counts))
    print("Flags for editorial review:", dict(Counter(row[3] for row in issues)))
    if args.report:
        with args.report.open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream, dialect="excel-tab")
            writer.writerow(("table", "line", "key", "flag", "English", "Simplified Chinese"))
            writer.writerows(issues)


if __name__ == "__main__":
    main()

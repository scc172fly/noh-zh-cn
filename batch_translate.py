# /// script
# requires-python = ">=3.12"
# dependencies = ["ctranslate2==4.9.1", "sentencepiece", "fonttools==4.69.1"]
# ///
"""Generate localized text from the installed 0.13.5 resources."""

import argparse
import json
import os
import re
import subprocess
import zipfile
import zlib
from pathlib import Path

import ctranslate2
import sentencepiece

from build import NEWS_JS, PROJECT, read_resource, read_translations


TABLES = ("interface", "client_messages", "game_messages", "entities", "bot_messages", "interface_test_suite")
TABLE_LINE = re.compile(r"^([\w.:-]+)([ \t]+)(\S.*?)\s*$")
HAN = re.compile(r"[\u3400-\u9fff]")
LATIN = re.compile(r"[A-Za-z]")
PROTECTED = re.compile(
    r"https?://[^\s<>]+|\$?\{[^{}\r\n]+\}|<[^<>\r\n]+>|"
    r"\^\d{3}|\^[A-Za-z*;!~]|\\(?:r\\n|[nrt\\])|%(?:\d+\$)?[diuoxXfFeEgGsc%]|"
    r"[-+]?\d+(?:[.,]\d+)*(?:[%％])?"
)
FILE_NAME = re.compile(r"\S+\.(?:tga|dds|png|ogg|wav|mp3|webp|entity|material|model|cfg|xml|lua|jpg)", re.I)
IDENTIFIER = re.compile(r"(?:[A-Za-z][\w.:-]*[/\\])+[\w.:-]+|[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+")
MECHANIC = re.compile(r"(?:_(?:description|simple|effect|boost|shopdescription|status))(?:[:_]|$)", re.I)
NATIVE_LABEL = re.compile(r'\b(?:label|content|tooltip)="([^"\r\n]+)"')
PLAIN_LABEL = re.compile(r"[A-Za-z][A-Za-z0-9 \-.,!?&()%/:+’]+")
KEEP_BRANDS = {"Jade", "Stripe", "Xsolla", "Discord", "Twitch", "YouTube", "HoN", "Steam"}
TECHNICAL_KEYS = re.compile(r"^Item_.*_(?:search_terms|shop_categories)$", re.I)
TERMS = {
    "Attack Damage": "攻击伤害",
    "Attack Speed": "攻击速度",
    "Cooldown": "冷却时间",
    "Damage": "伤害",
    "Damage per second": "每秒伤害",
    "Health": "生命值",
    "Health Regeneration": "生命恢复",
    "Magic Armor": "魔法护甲",
    "Magic Damage": "魔法伤害",
    "Magic Damage per second": "每秒魔法伤害",
    "Mana": "法力值",
    "Mana Regeneration": "法力恢复",
    "Movement Speed": "移动速度",
    "Physical Damage": "物理伤害",
    "Pure Damage": "纯粹伤害",
    "Silence": "沉默",
    "Speed": "速度",
    "Store": "商城",
    "Stun": "眩晕",
    "Stuns": "使其眩晕",
    "Target an enemy unit": "选择一个敌方单位",
    "Target a location": "选择一个地点",
    "Target a unit": "选择一个单位",
    "Taunt": "嘲讽",
    "Units": "单位",
    "seconds": "秒",
    "seconds.": "秒。",
    "second": "秒",
}


def table_rows(data):
    for index, line in enumerate(data.decode("utf-8-sig").splitlines()):
        match = TABLE_LINE.fullmatch(line)
        if match:
            yield index, match[1], match[3]


def protected_tokens(value):
    return tuple(match[0].replace("％", "%") for match in PROTECTED.finditer(value))


def translatable(source):
    return (
        bool(LATIN.search(PROTECTED.sub("", source)))
        and not FILE_NAME.fullmatch(source)
        and not IDENTIFIER.fullmatch(source)
        and not source.startswith(("/", "~/", "http://", "https://"))
        and not re.fullmatch(r"[A-Z][A-Z0-9]{0,2}|F\d{1,2}|(?:Alt|Ctrl|Shift)(?:\+[A-Za-z0-9]+)+", source)
    )


def technical_value(key, source):
    if TECHNICAL_KEYS.search(key):
        return True
    if key.startswith("chat_command_"):
        return (
            key.endswith("_short")
            or re.fullmatch(r"[a-z0-9_-]+", source) is not None
            or PROTECTED.sub("", source).lstrip("* ").startswith("/")
        )
    return False


def candidate_from_old(key, source, candidate, changed):
    if not candidate or not HAN.search(candidate) or protected_tokens(candidate) != protected_tokens(source):
        return None
    if MECHANIC.search(key) and key.startswith(("Ability_", "Item_", "State_")) and (
        changed is None or any(key.startswith(prefix) for prefix in changed)
    ):
        return None
    return candidate


def changed_entity_prefixes(data, workspace):
    cache = workspace / "changed-headings.json"
    if not cache.exists():
        return None
    headings = json.loads(cache.read_text(encoding="utf-8"))
    prefixes = set()
    for _, key, value in table_rows(data):
        owner = re.fullmatch(r"(Hero|Item)_([^_]+)_name", key)
        title = re.sub(r"[^a-z0-9]", "", value.lower())
        if not owner or len(title) < 4:
            continue
        if not any(re.sub(r"[^a-z0-9]", "", heading.lower()) == title for heading in headings):
            continue
        if owner[1] == "Hero":
            prefixes.update((f"Ability_{owner[2]}", f"State_{owner[2]}"))
        else:
            prefixes.add(f"Item_{owner[2]}_")
    return tuple(sorted(prefixes)) or None


def split_source(source):
    splits = []
    end = 0
    for match in PROTECTED.finditer(source):
        if match.start() > end:
            splits.append((False, source[end:match.start()]))
        splits.append((True, match[0]))
        end = match.end()
    if end < len(source):
        splits.append((False, source[end:]))
    return splits


def collect_jobs(model, checkpoint, jobs):
    memo = {}
    if checkpoint.exists():
        for line in checkpoint.read_text(encoding="utf-8").splitlines():
            if line:
                source, translated = json.loads(line)
                memo[source] = translated
    memo.update(TERMS)
    pending = sorted(set(jobs) - memo.keys(), key=lambda value: (len(value), value))
    print(f"Offline translation segments: {len(pending)} new, {len(memo)} cached.", flush=True)
    tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(model / "source.spm"))
    decoder = sentencepiece.SentencePieceProcessor(model_file=str(model / "target.spm"))
    translator = ctranslate2.Translator(
        str(model), device="cpu", compute_type="int8", intra_threads=min(6, os.cpu_count() or 4)
    )
    with checkpoint.open("a", encoding="utf-8") as stream:
        for start in range(0, len(pending), 48):
            batch = pending[start:start + 48]
            tokens = [[">>cmn_Hans<<", *tokenizer.encode(value, out_type=str)] for value in batch]
            outputs = translator.translate_batch(
                tokens, beam_size=2, max_batch_size=1600, batch_type="tokens", max_decoding_length=512
            )
            for value, output in zip(batch, outputs, strict=True):
                translated = decoder.decode(output.hypotheses[0]).strip()
                if (
                    translated and HAN.search(translated)
                    and not protected_tokens(translated)
                    and len(translated) <= max(220, 3 * len(value))
                ):
                    memo[value] = translated
                else:
                    memo[value] = value
                stream.write(json.dumps([value, memo[value]], ensure_ascii=False) + "\n")
            stream.flush()
            if start % 480 == 0 or start + len(batch) == len(pending):
                print(f"Translated {start + len(batch)}/{len(pending)} segments.", flush=True)
    return memo


def translated_from_segments(source, parts, memo):
    output = []
    for keep, part in parts:
        if keep or not translatable(part.strip()):
            output.append(part)
            continue
        value = part.strip()
        translated = memo[value]
        if part != source and value[-1] not in ".!?;:":
            translated = translated.rstrip("。；：!！")
        output.append(part[:len(part) - len(part.lstrip())] + translated + part[len(part.rstrip()):])
    result = "".join(output)
    if result != source and protected_tokens(source) == protected_tokens(result):
        return result
    return None


def generate(model, reference, workspace):
    rows = {}
    jobs = set()
    overrides = {table: {} for table in TABLES}
    references = {}
    hand = {
        "interface": read_translations("interface.zh-CN.tsv", "settings.zh-CN.tsv"),
        "client_messages": read_translations("chat.zh-CN.tsv"),
        "entities": read_translations("entities.zh-CN.tsv"),
    }
    archive = PROJECT.parent / "heroes of newerth" / "resources0.jz"
    with zipfile.ZipFile(archive) as current, zipfile.ZipFile(reference) as old:
        for table in TABLES:
            member = f"stringtables/{table}_en.str"
            data = read_resource(current, member)
            changed = changed_entity_prefixes(data, workspace) if table == "entities" else ()
            previous = {key: value for _, key, value in table_rows(old.read(member))}
            localized = hand.get(table, {})
            references[table] = {"crc32": zlib.crc32(data), "lines": overrides[table]}
            for index, key, source in table_rows(data):
                if key in localized or technical_value(key, source) or not translatable(source):
                    continue
                inherited = candidate_from_old(key, source, previous.get(key), changed)
                if inherited:
                    overrides[table][index] = inherited
                    continue
                parts = split_source(source)
                rows[table, index] = (key, source, parts, previous.get(key))
                jobs.update(part.strip() for keep, part in parts if not keep and translatable(part.strip()))
            print(f"{table}: {len(overrides[table])} reused; "
                  f"{sum(name == table for name, _ in rows)} queued.", flush=True)
    memo = collect_jobs(model, workspace / "translation-cache.jsonl", jobs)
    for (table, index), (key, source, parts, previous) in rows.items():
        result = translated_from_segments(source, parts, memo)
        if result:
            overrides[table][index] = result
        elif previous and HAN.search(previous) and protected_tokens(previous) == protected_tokens(source):
            overrides[table][index] = previous
    for table, rows_by_line in overrides.items():
        print(f"{table}: {len(rows_by_line)} localized rows.", flush=True)
    result = PROJECT / "strings.generated.zh-CN.json"
    temporary = result.with_suffix(".tmp")
    temporary.write_text(json.dumps(references, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(result)


def generate_surfaces(model, workspace):
    archive = PROJECT.parent / "heroes of newerth" / "resources0.jz"
    manual = json.loads((PROJECT / "literals.zh-CN.json").read_text(encoding="utf-8"))
    native = {}
    jobs = set()
    with zipfile.ZipFile(archive) as current:
        js = read_resource(current, NEWS_JS)
        for entry in current.infolist():
            path = entry.filename
            if not path.startswith("ui/") or not path.endswith((".interface", ".package")):
                continue
            if path in manual:
                continue
            source = read_resource(current, path, entry.CRC).decode("utf-8")
            candidates = sorted({
                label for label in NATIVE_LABEL.findall(source)
                if PLAIN_LABEL.fullmatch(label) and translatable(label)
                and label not in KEEP_BRANDS
                and not re.search(r"[_/]|[a-z][A-Z]|\.[a-z]{2,4}$", label)
            })
            if candidates:
                native[path] = {"crc32": entry.CRC, "phrases": candidates}

    listed = json.loads(subprocess.run(
        ["node", "--expose-internals", str(PROJECT / "extract-web-text.cjs")],
        input=js, stdout=subprocess.PIPE, check=True,
    ).stdout)
    web = [
        (start, end, value) for start, end, value in listed
        if translatable(value.strip()) and value.strip() not in KEEP_BRANDS
        and not re.fullmatch(r"\s*(?:[a-z][a-z0-9]*[A-Z][A-Za-z0-9]*|[\w-]+\.[\w.]+)\s*", value)
    ]
    parts = {
        value: split_source(value)
        for value in {text for _, _, text in web}
        | {text for file in native.values() for text in file["phrases"]}
    }
    for segments in parts.values():
        jobs.update(part.strip() for keep, part in segments if not keep and translatable(part.strip()))
    print(f"UI surfaces: {len(native)} native files, {len(web)} browser text occurrences.", flush=True)
    memo = collect_jobs(model, workspace / "surface-translation-cache.jsonl", jobs)
    translated = {
        value: result for value, segments in parts.items()
        if (result := translated_from_segments(value, segments, memo))
    }
    output = {
        "native": {
            path: {
                "crc32": file["crc32"],
                "phrases": {value: translated[value] for value in file["phrases"] if value in translated},
            }
            for path, file in native.items()
        },
        "web": {
            "crc32": zlib.crc32(js),
            "occurrences": [(start, end, translated[value]) for start, end, value in web if value in translated],
        },
    }
    result = PROJECT / "surfaces.generated.zh-CN.json"
    temporary = result.with_suffix(".tmp")
    temporary.write_text(json.dumps(output, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(result)
    print(f"Generated {len(output['web']['occurrences'])} browser text replacements.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--surfaces", action="store_true")
    arguments = parser.parse_args()
    arguments.workspace.mkdir(parents=True, exist_ok=True)
    if arguments.surfaces:
        generate_surfaces(arguments.model, arguments.workspace)
    elif arguments.reference:
        generate(arguments.model, arguments.reference, arguments.workspace)
    else:
        parser.error("--reference is required for string tables")

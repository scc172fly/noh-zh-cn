# /// script
# requires-python = ">=3.12"
# dependencies = ["fonttools==4.69.1", "numpy", "onnxruntime", "tokenizers"]
# ///
"""Rank bilingual text for editorial review using an offline E5 model."""

import argparse
import csv
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from zipfile import ZipFile

import numpy as np
from onnxruntime import InferenceSession, SessionOptions
from tokenizers import Tokenizer

from audit import HAN, TABLES, TECHNICAL_SUFFIX, key_value, lines
from build import NEWS_JS, PROJECT, TOKENS, read_resource, read_reviewed_translations, read_reviewed_web_text


FORMATTING = re.compile(r"<[^>\r\n]+>|https?://\S+|\^\d{3}|\^[a-zA-Z*;!~]")
WHITESPACE = re.compile(r"\s+")
LATIN_WORD = re.compile(r"[a-zA-Z]{2,}")
REPEATED = re.compile(r"([\u3400-\u9fff]{2,8})(?:[,\s，。]+\1){2,}")


def clean(value):
    return WHITESPACE.sub(" ", FORMATTING.sub("", re.sub(r"\\+[nrt]", " ", value))).strip()


def reviewed_surface_rows(base):
    surfaces = json.loads((PROJECT / "surfaces.generated.zh-CN.json").read_text(encoding="utf-8"))
    manual = json.loads((PROJECT / "reviewed-literals.zh-CN.json").read_text(encoding="utf-8"))
    for resource_name, entry in surfaces["native"].items():
        for source, translated in entry["phrases"].items():
            if source not in manual:
                yield "native", resource_name, source, translated, ""
    script = read_resource(base, NEWS_JS)
    result = subprocess.run(
        ["node", "--expose-internals", str(PROJECT / "extract-web-text.cjs")],
        input=script, stdout=subprocess.PIPE, check=True,
    )
    source_by_range = {(start, end): source for start, end, source in json.loads(result.stdout)}
    reviewed_web = read_reviewed_web_text()
    for start, end, translated in surfaces["web"]["occurrences"]:
        if start not in reviewed_web:
            yield "web", str(start), source_by_range[start, end], translated, ""


def candidates(base, patch, reference):
    reviewed = read_reviewed_translations()
    for table in TABLES:
        member = f"stringtables/{table}_en.str"
        source_lines = lines(read_resource(base, member))
        target_lines = lines(patch.read(f"stringtables/{table}_zh.str"))
        previous = dict(filter(None, map(key_value, lines(reference.read(member)))))
        for index, (source_line, translated_line) in enumerate(zip(source_lines, target_lines), 1):
            source = key_value(source_line)
            translation = key_value(translated_line)
            if source is None or translation is None:
                continue
            key, text = source
            choices = reviewed.get(table, {})
            if key in choices or f"{key}@{index}" in choices or key.endswith(TECHNICAL_SUFFIX):
                continue
            yield table, key, text, translation[1], previous.get(key, "")
    yield from reviewed_surface_rows(base)


def embeddings(model, texts, cache_path):
    tokenizer = Tokenizer.from_file(str(model / "tokenizer.json"))
    tokenizer.enable_truncation(max_length=512)
    tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
    options = SessionOptions()
    options.intra_op_num_threads = min(5, os.cpu_count() or 4)
    session = InferenceSession(str(model / "model.onnx"), options, providers=["CPUExecutionProvider"])
    input_names = {entry.name for entry in session.get_inputs()}
    requested = set(texts)
    with sqlite3.connect(cache_path) as cache:
        cache.execute("CREATE TABLE IF NOT EXISTS embeddings (text TEXT PRIMARY KEY, vector BLOB NOT NULL)")
        vectors = {
            text: np.frombuffer(vector, dtype=np.float32)
            for text, vector in cache.execute("SELECT text, vector FROM embeddings")
            if text in requested
        }
    ordered = sorted(requested - vectors.keys(), key=len)
    print(f"Loaded {len(vectors)} prepared vectors; {len(ordered)} remaining.", flush=True)
    for start in range(0, len(ordered), 48):
        batch = ordered[start:start + 48]
        encodings = tokenizer.encode_batch(["query: " + text for text in batch])
        token_ids = np.asarray([entry.ids for entry in encodings], dtype=np.int64)
        mask = np.asarray([entry.attention_mask for entry in encodings], dtype=np.int64)
        model_inputs = {"input_ids": token_ids, "attention_mask": mask}
        if "token_type_ids" in input_names:
            model_inputs["token_type_ids"] = np.zeros_like(token_ids)
        hidden = session.run(None, model_inputs)[0]
        pooled = (hidden * mask[..., None]).sum(axis=1).astype(np.float32)
        pooled /= mask.sum(axis=1, keepdims=True)
        pooled /= np.linalg.norm(pooled, axis=1, keepdims=True)
        results = list(zip(batch, pooled, strict=True))
        vectors.update(results)
        with sqlite3.connect(cache_path) as cache:
            cache.executemany("INSERT OR REPLACE INTO embeddings VALUES (?, ?)",
                              ((text, vector.tobytes()) for text, vector in results))
        if start % 2400 == 0 or start + len(batch) == len(ordered):
            print(f"Scored {start + len(batch)}/{len(ordered)} unique segments.", flush=True)
    return vectors


def review(model, reference_path, report, mechanics_only):
    with (
        ZipFile(PROJECT.parent / "heroes of newerth" / "resources0.jz") as base,
        ZipFile(PROJECT / "resources0.jz") as patch,
        ZipFile(reference_path) as reference,
    ):
        rows = [
            (table, key, source, target, previous)
            for table, key, source, target, previous in candidates(base, patch, reference)
            if LATIN_WORD.search(clean(source)) and HAN.search(target)
            and (not mechanics_only or (table == "entities" and key.startswith(("Ability_", "Item_", "State_"))))
        ]
    prepared = []
    for table, key, source, target, previous in rows:
        pair = [clean(value) for value in (source, target)]
        old = clean(previous) if previous != target and HAN.search(previous) else ""
        if old and sorted(TOKENS.findall(source)) != sorted(TOKENS.findall(previous)):
            old = ""
        prepared.append((*pair, old))
    vectors = embeddings(model, (value for record in prepared for value in record if value),
                         model / "review-vectors.sqlite")
    ranked = []
    for row, (source, target, old) in zip(rows, prepared, strict=True):
        if not source or not target:
            continue
        score = float(vectors[source] @ vectors[target])
        old_score = float(vectors[source] @ vectors[old]) if old else None
        bilingual_gap = (old_score - score) if old_score is not None else 0
        penalty = 0.12 if REPEATED.search(target) else 0
        ranked.append((score - max(0, bilingual_gap) - penalty, score, old_score, *row))
    with report.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, dialect="excel-tab")
        writer.writerow(("priority", "similarity", "previous_similarity", "table", "key", "English", "Chinese", "Chinese 0.12.6"))
        for priority, score, old_score, *row in sorted(ranked, key=lambda row: (row[0], row[3], row[4])):
            writer.writerow((f"{priority:.4f}", f"{score:.4f}", f"{old_score:.4f}" if old_score is not None else "", *row))
    print(f"Ranked {len(ranked)} bilingual entries. Scores prioritize review and do not certify accuracy.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--mechanics-only", action="store_true")
    args = parser.parse_args()
    review(args.model, args.reference, args.report, args.mechanics_only)

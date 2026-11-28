"""Build the test pack's Chinese hero names from the rendered Chinese hero pages."""

import argparse
from html import unescape
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from zipfile import ZIP_STORED, ZipFile


SOURCE = Path(__file__).resolve().parent
HERO_HEADING = re.compile(
    r'<h1\b[^>]*>\s*<span class="zh-text" data-en="([^"]+)" data-zh="([^"]+)">'
)
STRING_ENTRY = re.compile(r"^([\w.:-]+)([ \t]+)([^\r\n]*)", re.M)
PRACTICE_LABEL = re.compile(r'''\["(Hero_\w+)"\]\s*=\s*'(honzh_ui_\d+)' ''', re.X)


def entries(text):
    return {match[1]: match[3] for match in STRING_ENTRY.finditer(text)}


def read_site_names(site):
    data = json.loads((site / "source/gamedata.json").read_text(encoding="utf-8-sig"))
    titles = {}
    for page in (site / "dist/learnatorium/heroes").glob("*/index.html"):
        heading = HERO_HEADING.search(page.read_text(encoding="utf-8"))
        if heading is None:
            raise ValueError(f"Missing hero heading in {page}")
        english, chinese = map(unescape, heading.groups())
        if english in titles:
            raise ValueError(f"Duplicate hero heading {english}")
        titles[english] = chinese
    names = {hero["name"] + "_name": (hero["translatedName"], titles[hero["translatedName"]])
             for hero in data["heroes"]}
    if not names or len(names) != len(titles) or len(names) != len(data["heroes"]):
        raise ValueError("Hero pages and game data do not have a one-to-one mapping")
    return names


def replace_entries(text, replacements):
    return STRING_ENTRY.sub(lambda m: m[1] + m[2] + replacements.get(m[1], m[3]), text)


def rewrite_pack(original, names, output):
    name_table = "stringtables/entities_zh.str"
    labels_table = "stringtables/interface_zh.str"
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(original) as pack:
        canonical = {key: chinese for key, (_, chinese) in names.items()}
        old_entities = pack.read(name_table).decode("utf-8-sig")
        names_in_pack = entries(old_entities)
        missing = canonical.keys() - names_in_pack.keys()
        if missing:
            raise ValueError(f"Missing game hero name keys: {sorted(missing)}")
        canonical["Hero_PyromancerTutorial_name"] = canonical["Hero_Pyromancer_name"]
        old_interface = pack.read(labels_table).decode("utf-8-sig")
        label_keys = dict(PRACTICE_LABEL.findall(pack.read("ui/scripts/fe3/player_hosted.lua").decode("utf-8")))
        for key in names:
            if key[:-5] not in label_keys:
                raise ValueError(f"Missing practice label for {key}")
        labels = {label_keys[key[:-5]]: value for key, value in canonical.items() if key[:-5] in label_keys}

        # Rename the hero's old display name in its own localized overview as well.
        for key, name in list(canonical.items()):
            old_name = names_in_pack[key]
            if old_name == name:
                continue
            for suffix in ("description", "role"):
                entry = key[:-4] + suffix
                if entry in names_in_pack:
                    canonical[entry] = names_in_pack[entry].replace(old_name, name)

        updated = {
            name_table: replace_entries(old_entities, canonical).encode("utf-8-sig"),
            labels_table: replace_entries(old_interface, labels).encode("utf-8-sig"),
        }
        with NamedTemporaryFile(dir=output.parent, suffix=".jz", delete=False) as temporary:
            staged = Path(temporary.name)
        try:
            with ZipFile(staged, "w", ZIP_STORED) as target:
                for member in pack.infolist():
                    data = updated[member.filename] if member.filename in updated else pack.read(member)
                    target.writestr(member, data)
            with ZipFile(staged) as checked:
                assert checked.testzip() is None
                for filename, expected in ((name_table, canonical), (labels_table, labels)):
                    actual = entries(checked.read(filename).decode("utf-8-sig"))
                    assert all(actual.get(key) == value for key, value in expected.items())
            staged.replace(output)
        finally:
            staged.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path, help="reference site root with a built dist directory")
    parser.add_argument("original", type=Path, help="existing practice language archive")
    parser.add_argument("--output", type=Path, required=True, help="destination language archive")
    arguments = parser.parse_args()
    names = read_site_names(arguments.site)
    rewrite_pack(arguments.original, names, arguments.output)
    out = SOURCE / "hero-names.tsv"
    out.write_text("entity_id\tenglish\tchinese\n" + "".join(
        f"{key[:-5]}\t{english}\t{chinese}\n" for key, (english, chinese) in sorted(names.items())
    ), encoding="utf-8-sig")
    print(f"Verified {len(names)} hero names in the client and the practice list")

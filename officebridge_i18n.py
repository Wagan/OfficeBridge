# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 18.12.2026
"""Shared UTF-8 resources. Only the standalone checker requires complete translations."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys
from types import MappingProxyType

ROOT = Path(__file__).resolve().parent / "locales"
TOKEN = re.compile(r"\{([a-z][a-z0-9_]*)\}")
UNSAFE = re.compile(r"[<>\x00-\x08\x0b-\x1f\ud800-\udfff]|(?:java|vb)script\s*:|"
                    r"\bon[a-z]+\s*=|\b(?:eval|exec|alert|function|__import__)\s*\(|"
                    r"\b(?:document|window)\s*\.|data\s*:\s*text/html|\$\{", re.I)
RESERVED = {"prototype", "constructor", "__proto__"}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result or key in RESERVED:
            raise ValueError("duplicate or reserved key")
        result[key] = value
    return result


def parameters(value):
    if not isinstance(value, str) or not value.strip() or UNSAFE.search(value):
        raise ValueError("expected safe plain text")
    if re.search(r"[{}]", TOKEN.sub("", value)):
        raise ValueError("invalid placeholder")
    return Counter(TOKEN.findall(value))


def read_pack(path, base, strict):
    code = path.stem
    if (not re.fullmatch("[a-z]{2,3}", code) or path.name != code + ".json"
            or path.is_symlink() or path.is_junction() or not path.is_file()
            or path.resolve().parent != path.parent.resolve()):
        raise ValueError("invalid catalog path")
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if not isinstance(data, dict) or set(data) != {"meta", "messages"}:
        raise ValueError("invalid catalog")
    meta, messages = data["meta"], data["messages"]
    if (not isinstance(meta, dict) or set(meta) != {"code", "nativeName"}
            or meta["code"] != code or parameters(meta["nativeName"])
            or "\n" in meta["nativeName"] or not isinstance(messages, dict)):
        raise ValueError("invalid metadata or messages")
    if base is None:
        if not messages:
            raise ValueError("empty English catalog")
        for key, value in messages.items():
            if (not re.fullmatch(r"[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+", key)
                    or RESERVED.intersection(key.split("."))):
                raise ValueError("invalid English key")
            try:
                parameters(value)
            except ValueError as exc:
                raise ValueError(f"{key} - {exc}") from exc
    else:
        if strict and messages.keys() != base.keys():
            raise ValueError(f"missing {sorted(base.keys()-messages.keys())}, extra {sorted(messages.keys()-base.keys())}")
        clean = dict(base)
        for key, original in base.items():
            try:
                if parameters(messages.get(key)) != parameters(original):
                    raise ValueError("placeholder mismatch")
                clean[key] = messages[key]
            except ValueError as exc:
                if strict:
                    raise ValueError(f"{key} - {exc}") from exc
        messages = clean
    return MappingProxyType({"meta": MappingProxyType(meta), "messages": MappingProxyType(messages)})


def discover(root=ROOT, strict=False):
    if root.is_symlink() or root.is_junction():
        raise ValueError("linked locale directory")
    files = sorted(p for p in root.iterdir() if p.suffix.lower() == ".json")
    english = next((p for p in files if p.name == "en.json"), None)
    if not english:
        raise ValueError("missing en.json")
    packs = {"en": read_pack(english, None, True)}
    for path in files:
        if path == english:
            continue
        try:
            if path.stem in packs:
                raise ValueError("duplicate language")
            packs[path.stem] = read_pack(path, packs["en"]["messages"], strict)
        except (ValueError, OSError, RecursionError) as exc:
            if strict:
                raise ValueError(f"{path.name} - {exc}") from exc
    if strict and not {"ru", "hy"} <= packs.keys():
        raise ValueError("missing required ru.json or hy.json")
    return MappingProxyType(packs)


def language(preference):
    code = str(preference).lower().replace("_", "-").split("-")[0]
    return code if code in PACKS else "en"


def translate(key, lang=None, /, **params):
    messages = PACKS[language(lang or os.getenv("OFFICEBRIDGE_LANG", "en"))]["messages"]
    return TOKEN.sub(lambda match: str(params[match[1]]), messages[key])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--message")
    args = parser.parse_args()
    try:
        PACKS = discover(strict=args.check)
        if args.check:
            print(f"OK - {len(PACKS)} languages, {len(PACKS['en']['messages'])} keys each")
        elif args.message:
            print(translate(args.message))
        else:
            parser.print_help()
    except (ValueError, OSError, RecursionError, KeyError) as exc:
        sys.exit(f"Invalid OfficeBridge resources - {exc}")
else:
    try:
        PACKS = discover()
    except (ValueError, OSError, RecursionError):
        raise SystemExit("Cannot load OfficeBridge English resources. Check locales/en.json.") from None

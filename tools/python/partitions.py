"""Resolve the application Flash map once for reporting, linking and storage access."""

import argparse
import json
from pathlib import Path
import re
import runpy

from template_packs import load_project

SDK = Path(__file__).resolve().parents[2]


def unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"duplicate field {name!r}")
        result[name] = value
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def capacity(value, name):
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]*[KM]", value):
        return int(value[:-1]) * (1024 if value[-1] == "K" else 1024 ** 2)
    raise ValueError(f"{name}: expected positive bytes or a size such as 64K or 1M")


def geometry(flash):
    """Enumerate erase boundaries across contiguous banks, including the exclusive end."""
    cursor = int(flash["address"], 0)
    banks, edges = [cursor], {cursor}
    for bank in flash["banks"]:
        for region in bank["regions"]:
            count = region["count"]
            size = capacity(region["erase_size"], "erase_size")
            if type(count) is not int or count < 1 or size % flash["write_size"]:
                raise ValueError("invalid Flash region")
            for _ in range(count):
                cursor += size
                edges.add(cursor)
        if cursor == banks[-1]:
            raise ValueError("empty Flash bank")
        banks.append(cursor)
    return banks, edges


def resolve(config, flash, profile=None):
    if not isinstance(config, dict):
        raise ValueError("expected an object with boot, slot and storage")
    unknown = set(config) - {"boot", "slot", "storage"}
    if unknown:
        raise ValueError(f"unknown field {sorted(unknown)[0]!r}, expected boot, slot or storage")
    banks, edges = geometry(flash)
    base, end = banks[0], banks[-1]
    storage = config.get("storage", [])
    if not isinstance(storage, list):
        raise ValueError("storage must be an ordered array of {name, size} entries (tail first)")
    cursor = end
    rows = []
    ids = set()
    for index, item in enumerate(storage):
        if not isinstance(item, dict) or set(item) != {"name", "size"} or not isinstance(item["name"], str):
            raise ValueError(f"storage[{index}] requires a string name and a size")
        name, value = item["name"], item["size"]
        key = name.upper()
        if not re.fullmatch("[a-zA-Z][a-zA-Z0-9_]*", name) or key in ids or key in {
                "COUNT", "PARTITIONS", "OK", "E_INVALID", "E_RANGE", "E_ALIGN", "E_IO"}:
            raise ValueError(f"invalid or conflicting storage identifier {name!r}")
        ids.add(key)
        size = capacity(value, f"storage.{name}")
        cursor -= size
        if cursor < base:
            raise ValueError(f"storage.{name} exceeds Flash by {base - cursor} bytes")
        if cursor not in edges:
            boundary = max(edge for edge in edges if edge < cursor)
            raise ValueError(f"storage.{name} is not erase-aligned, round up to {size + cursor - boundary} bytes")
        rows.append(dict(name=name, address=cursor, size=size))

    boot = capacity(config["boot"], "boot") if "boot" in config else None
    slot = config.get("slot", "auto")
    slot = None if slot == "auto" else capacity(slot, "slot")
    if profile is None:
        if cursor == base:
            raise ValueError("no space left for APP")
        return rows, None, [("APP", base, cursor)]

    rules = runpy.run_path(str(SDK / "packages/mcuboot/mcuboot_layouts.py"))
    layout, ranges = rules["resolve_offset"](profile, flash, banks, edges, cursor, boot, slot)
    return rows, layout, ranges


def project_layout(project_root, *, optional=False):
    """Read installed application configuration for both the build and release checks."""
    project = load_project(project_root)
    if optional and not any(item["destination"] == "partitions.json" for item in project.board.data["files"]):
        return [], None, []
    chip = SDK / "arch" / project.board.data["board"]["arch"] / "flash.json"
    if not chip.is_file():
        raise ValueError(f"{project.board.id} does not provide a Flash layout")
    profile = None
    if any(pack.id == "support/mcuboot" for pack in project.packs):
        profile = read(SDK / "templates/boards" / project.board.id.split("/")[1] / "mcuboot/layout.json")
    return resolve(read(Path(project_root) / "partitions.json"), read(chip), profile)


def write_if_changed(path, text):
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def generate(output, rows, layout, app_size):
    if layout:
        write_if_changed(output / "mcuboot/layout.json", json.dumps(layout, indent=2) + "\n")
    ids = "".join(f"    BOARD_FLASH_{r['name'].upper()},\n" for r in rows)
    table = ", ".join(f"{{{r['address']:#x}u, {r['size']}u}}" for r in rows)
    write_if_changed(output / "board/flash_ids.h", f"""#pragma once
/** 由应用 partitions.json 生成，分区编号仅在当前固件内有效。 */
typedef enum {{
{ids}    BOARD_FLASH_COUNT
}} board_flash_id_t;
/** 板级实现使用的物理地址和容量表，应用请使用分区标识。 */
#define BOARD_FLASH_PARTITIONS {{{table}}}
""")
    write_if_changed(output / "partitions.cmake",
                     f"set(FLY_FLASH_SIZE {app_size:#x})\nset(FLY_STORAGE_COUNT {len(rows)})\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        rows, layout, ranges = project_layout(args.project)
        print("Flash partitions (end exclusive)")
        for name, start, end in ranges + [("storage." + r["name"], r["address"], r["address"] + r["size"])
                                          for r in reversed(rows)]:
            if start != end:
                print(f"  {name:20} {start:#010x} .. {end:#010x}  {(end-start)/1024:g} KiB")
        if args.output:
            app_size = next(end - start for name, start, end in ranges if name == "APP")
            generate(args.output, rows, layout, app_size)
    except (ValueError, OSError, KeyError) as error:
        parser.exit(2, f"partitions.json: {error}\n")


if __name__ == "__main__":
    main()

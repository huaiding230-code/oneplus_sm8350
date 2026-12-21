#!/usr/bin/env python3
"""Remove Priority UID Filter, SUS_MAP, and SUS_KSTAT from Linux 5.4 kernel patches."""
from __future__ import annotations
import re
import sys
from pathlib import Path

def remove_added_if_blocks(text: str, macro: str) -> str:
    lines = text.splitlines()
    marker = f"+#ifdef {macro}"
    i = 0
    while i < len(lines):
        if lines[i] != marker:
            i += 1
            continue
        depth = 0
        end = None
        for j in range(i, len(lines)):
            line = lines[j]
            if line.startswith(("+#if ", "+#ifdef ", "+#ifndef ")):
                depth += 1
            elif line.startswith("+#endif"):
                depth -= 1
                if depth == 0:
                    end = j
                    break
        if end is None:
            raise ValueError(f"Unclosed conditional block: {macro}")
        del lines[i:end + 1]
    return "\n".join(lines)

def remove_range(text: str, start: str, end: str) -> str:
    lines = text.splitlines()
    try:
        first = lines.index(start)
        last = lines.index(end, first)
    except ValueError as exc:
        raise ValueError(f"Missing patch marker: {exc}") from exc
    del lines[first:last + 1]
    return "\n".join(lines)

def remove_lines(text: str, patterns: list[str]) -> str:
    regexes = [re.compile(p) for p in patterns]
    return "\n".join(
        line for line in text.splitlines()
        if not any(rx.search(line) for rx in regexes)
    )

def clean_header(text: str) -> str:
    compatibility = False
    priority_removed_number = None
    output = []
    for line in text.splitlines():
        if line.startswith("# 与 Linux 5.10"):
            compatibility = True
            priority_removed_number = None
        if re.match(r"^# \[\d+\] SuS Kstat 支持", line):
            continue
        if re.match(r"^# \[\d+\] SUS Map 支持", line):
            continue
        if re.match(r"^# \[\d+\] Kstat：5\.10", line):
            continue
        if line.startswith("# [06] 其余路径、挂载、Kstat、Map、"):
            line = line.replace("Kstat、Map、", "")
        priority_match = re.match(r"^# \[(\d+)\] 优先级 UID 过滤", line)
        if priority_match:
            if not compatibility:
                priority_removed_number = int(priority_match.group(1))
            continue
        match = re.match(r"^# \[(\d+)\](.*)$", line)
        if match:
            original_number = int(match.group(1))
            number = original_number
            if compatibility and number >= 5:
                number -= 1
            elif not compatibility and number >= 7:
                number -= 2
            if priority_removed_number is not None and original_number > priority_removed_number:
                number -= 1
            line = f"# [{number:02d}]{match.group(2)}"
        output.append(line)
    return "\n".join(output)

def clean_stat_getattr(section: str) -> str:
    lines = section.splitlines()
    opening = None
    for i, line in enumerate(lines):
        if (line == "+#ifdef CONFIG_KSU_SUSFS_SUS_KSTAT" and i > 0
                and lines[i - 1].strip() == "if (inode->i_op->getattr)"):
            opening = i
            break
    if opening is not None:
        try:
            else_line = lines.index("+#else", opening)
            end_line = lines.index(
                "+#endif // #ifdef CONFIG_KSU_SUSFS_SUS_KSTAT", else_line)
        except ValueError as exc:
            raise ValueError("Cannot isolate fs/stat.c getattr wrapper") from exc
        del lines[end_line]
        del lines[opening:else_line + 1]
    return remove_added_if_blocks(
        "\n".join(lines), "CONFIG_KSU_SUSFS_SUS_KSTAT")

def recalculate_hunks(section: str) -> str:
    lines = section.splitlines()
    output = []
    i = 0
    removed_new_lines = 0
    pattern = re.compile(
        r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")
    while i < len(lines):
        match = pattern.match(lines[i])
        if not match:
            output.append(lines[i])
            i += 1
            continue
        old_start = int(match.group(1))
        new_start = int(match.group(3))
        old_original = int(match.group(2) or 1)
        new_original = int(match.group(4) or 1)
        suffix = match.group(5)
        i += 1
        body = []
        while i < len(lines) and lines[i].startswith((" ", "+", "-", "\\")):
            body.append(lines[i])
            i += 1
        old_count = sum(line.startswith((" ", "-")) for line in body)
        new_count = sum(line.startswith((" ", "+")) for line in body)
        if old_count != old_original:
            raise ValueError(
                f"Old hunk count mismatch at {old_start}: "
                f"{old_original} expected, {old_count} found")
        removed_here = max(0, new_original - new_count)
        if any(line.startswith(("+", "-")) for line in body):
            output.append(
                f"@@ -{old_start},{old_count} "
                f"+{max(0, new_start - removed_new_lines)},{new_count} @@{suffix}")
            output.extend(body)
        removed_new_lines += removed_here
    return "\n".join(output)

def prune_patch(source: str) -> str:
    sections = re.split(r"(?=^diff --git )", source, flags=re.MULTILINE)
    output = [clean_header(sections[0])]
    for section in sections[1:]:
        match = re.match(r"^diff --git a/(.+?) b/", section)
        path = match.group(1) if match else ""
        if path == "fs/notify/fdinfo.c":
            section = remove_added_if_blocks(
                section, "CONFIG_KSU_SUSFS_SUS_KSTAT")
            section = section.replace(
                "+#if defined(CONFIG_KSU_SUSFS_SUS_MOUNT) || defined(CONFIG_KSU_SUSFS_SUS_KSTAT)",
                "+#ifdef CONFIG_KSU_SUSFS_SUS_MOUNT")
            section = section.replace(
                "+#endif // #if defined(CONFIG_KSU_SUSFS_SUS_MOUNT) || defined(CONFIG_KSU_SUSFS_SUS_KSTAT)",
                "+#endif // #ifdef CONFIG_KSU_SUSFS_SUS_MOUNT")
        elif path == "fs/proc/base.c":
            section = remove_added_if_blocks(
                section, "CONFIG_KSU_SUSFS_SUS_MAP")
            section = section.replace(
                "+#if defined(CONFIG_KSU_SUSFS_SUS_MAP) || defined(CONFIG_KSU_SUSFS_OPEN_REDIRECT)",
                "+#ifdef CONFIG_KSU_SUSFS_OPEN_REDIRECT")
        elif path == "fs/proc/fd.c":
            section = remove_added_if_blocks(
                section, "CONFIG_KSU_SUSFS_SUS_KSTAT")
            section = section.replace(
                "+#if defined(CONFIG_KSU_SUSFS_SUS_MOUNT) || defined(CONFIG_KSU_SUSFS_SUS_KSTAT)",
                "+#ifdef CONFIG_KSU_SUSFS_SUS_MOUNT")
            section = section.replace(
                "+#endif // #if defined(CONFIG_KSU_SUSFS_SUS_MOUNT) || defined(CONFIG_KSU_SUSFS_SUS_KSTAT)",
                "+#endif // #ifdef CONFIG_KSU_SUSFS_SUS_MOUNT")
        elif path == "fs/proc/task_mmu.c":
            section = remove_added_if_blocks(
                section, "CONFIG_KSU_SUSFS_SUS_KSTAT")
            section = remove_added_if_blocks(
                section, "CONFIG_KSU_SUSFS_SUS_MAP")
            section = section.replace(
                "+#if defined(CONFIG_KSU_SUSFS_SUS_KSTAT) || defined(CONFIG_KSU_SUSFS_SUS_MAP) || defined(CONFIG_KSU_SUSFS_OPEN_REDIRECT)",
                "+#ifdef CONFIG_KSU_SUSFS_OPEN_REDIRECT")
        elif path in ("fs/susfs.c", "include/linux/susfs.h"):
            section = remove_added_if_blocks(
                section, "CONFIG_KSU_SUSFS_SUS_KSTAT")
            section = remove_added_if_blocks(
                section, "CONFIG_KSU_SUSFS_SUS_MAP")
            section = remove_added_if_blocks(
                section, "CONFIG_KSU_SUSFS_PRIORITY_UID_FILTER")
            section = remove_lines(
                section, [
                    r"^\+/\* sus_kstat \*/$", r"^\+/\* sus_map \*/$",
                    r"^\+/\* priority uid filter \*/$",
                    r"^\+/\* getpriority uid filter \*/$"])
        elif path == "include/linux/susfs_def.h":
            section = remove_lines(section, [
                r"^\+#define CMD_SUSFS_(ADD|UPDATE)_SUS_KSTAT\b",
                r"^\+#define CMD_SUSFS_ADD_SUS_KSTAT_STATICALLY\b",
                r"^\+#define CMD_SUSFS_ADD_SUS_MAP\b",
                r"^\+#define CMD_SUSFS_SET_PRIORITY_UID_FILTER\b",
                r"^\+#define AS_FLAGS_SUS_KSTAT\b",
                r"^\+#define AS_FLAGS_SUS_MAP\b",
                r"^\+#define STATX_SUS_KSTAT\b",
                r"^\+#define STATX_SUS_KSTAT_FUSE\b",
                r"^\+/\* sus_kstat \*/$",
                r"^\+/\* sus_map \*/$"])
            section = remove_range(
                section,
                "+#define SUSFS_IS_INODE_SUS_MAP(inode) \\",
                "+\t\tsusfs_is_current_proc_umounted_app()")
            section = remove_range(
                section,
                "+static inline bool susfs_is_current_app_uid(void) {",
                "+}")
        elif path == "fs/stat.c":
            section = clean_stat_getattr(section)
        elif path == "fs/statfs.c":
            section = remove_added_if_blocks(
                section, "CONFIG_KSU_SUSFS_SUS_KSTAT")
        elif path == "mm/memory.c":
            section = remove_added_if_blocks(
                section, "CONFIG_KSU_SUSFS_SUS_MAP")

        if path in ("block/ioprio.c", "kernel/sys.c"):
            section = remove_added_if_blocks(
                section, "CONFIG_KSU_SUSFS_PRIORITY_UID_FILTER")

        section = recalculate_hunks(section)
        if (re.search(r"^@@ ", section, re.MULTILINE)
                and re.search(r"^[+-][^+-]", section, re.MULTILINE)):
            output.append(section)
    result = "".join(output)
    return result if result.endswith("\n") else result + "\n"

def clean_sukisu_header(text: str) -> str:
    lines = text.splitlines()
    output = []
    removed_items = 0
    for line in lines:
        match = re.match(r"^# \[(\d+)\](.*)$", line)
        if not match:
            removed_items = 0
            if re.search(r"优先级\s*UID|priority\s+uid", line, re.IGNORECASE):
                continue
            output.append(line)
            continue
        if re.search(r"优先级\s*UID|priority\s+uid", match.group(2), re.IGNORECASE):
            removed_items += 1
            continue
        number = max(1, int(match.group(1)) - removed_items)
        output.append(f"# [{number:02d}]{match.group(2)}")
    return "\n".join(output)


def prune_sukisu_patch(source: str) -> str:
    sections = re.split(r"(?=^diff --git )", source, flags=re.MULTILINE)
    output = [clean_sukisu_header(sections[0])]
    for section in sections[1:]:
        match = re.match(r"^diff --git a/(.+?) b/", section)
        path = match.group(1) if match else ""
        if path == "kernel/manager/pkg_observer.c":
            section = remove_added_if_blocks(
                section, "CONFIG_KSU_SUSFS_PRIORITY_UID_FILTER")
        section = recalculate_hunks(section)
        if (re.search(r"^@@ ", section, re.MULTILINE)
                and re.search(r"^[+-][^+-]", section, re.MULTILINE)):
            output.append(section)
    result = "".join(output)
    forbidden = re.compile(
        r"CONFIG_KSU_SUSFS_PRIORITY_UID_FILTER|"
        r"susfs_parse_priority_app_strings|priority uid refresh|"
        r"优先级\s*UID|priority\s+uid",
        re.IGNORECASE)
    remaining = [
        f"{line_number}: {line}"
        for line_number, line in enumerate(result.splitlines(), 1)
        if forbidden.search(line)
    ]
    if remaining:
        raise SystemExit("Priority UID Filter code remains in SukiSU patch:\n" + "\n".join(remaining))
    return result if result.endswith("\n") else result + "\n"


def main() -> None:
    if len(sys.argv) not in (2, 3):
        raise SystemExit(
            f"Usage: {Path(sys.argv[0]).name} KERNEL_PATCH_FILE [SUKISU_PATCH_FILE]")
    kernel_path = Path(sys.argv[1])
    kernel_result = prune_patch(kernel_path.read_text(encoding="utf-8"))
    kernel_path.write_text(kernel_result, encoding="utf-8")
    if len(sys.argv) == 3:
        sukisu_path = Path(sys.argv[2])
        sukisu_result = prune_sukisu_patch(
            sukisu_path.read_text(encoding="utf-8"))
        sukisu_path.write_text(sukisu_result, encoding="utf-8")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Apply narrow warning and input-validation fixes to pinned build sources."""

from pathlib import Path
import sys

if len(sys.argv) != 3:
    raise SystemExit("usage: fix-build-warnings.py KERNELPATCH_DIR KERNEL_SOURCE_DIR")

kp = Path(sys.argv[1])
kernel = Path(sys.argv[2])


def replace_once(path: Path, old: str, new: str) -> None:
    data = path.read_text()
    count = data.count(old)
    if count != 1:
        raise SystemExit(f"{path}: expected one match, found {count}: {old!r}")
    path.write_text(data.replace(old, new, 1))


def replace_count(path: Path, old: str, new: str, expected: int) -> None:
    data = path.read_text()
    count = data.count(old)
    if count != expected:
        raise SystemExit(f"{path}: expected {expected} matches, found {count}: {old!r}")
    path.write_text(data.replace(old, new))


# The SELinux version predicates are header-local helpers used by several
# translation units. Inline prevents an unused out-of-line copy in callers
# that only need a subset of the predicates.
selinux_header = kp / "kernel/patch/include/selinux_hide.h"
for name in (
    "selinux_hide_is_supported",
    "selinux_hide_is_new_version",
    "selinux_hide_is_without_sepolicy_state_version",
):
    replace_once(
        selinux_header,
        f"static bool {name}(void)",
        f"static inline bool {name}(void)",
    )

# This legacy variable has no reads or writes beyond its declaration.
replace_once(
    kp / "kernel/patch/android/userd.c",
    "static int global_pkg_pos = 0;\n",
    "",
)

# uint64_t is unsigned long on the x86_64 host. Match %llx explicitly.
kallsym = kp / "tools/kallsym.c"
replace_once(
    kallsym,
    'tools_logi("kallsyms_relative_base offset: 0x%08x, value: 0x%llx\\n", pos,\n'
    "                       value);",
    'tools_logi("kallsyms_relative_base offset: 0x%08x, value: 0x%llx\\n", pos,\n'
    "                       (unsigned long long)value);",
)
replace_once(
    kallsym,
    'tools_logi("kernel base address: 0x%08llx\\n", info->kernel_base);',
    'tools_logi("kernel base address: 0x%08llx\\n", '
    '(unsigned long long)info->kernel_base);',
)
replace_once(
    kallsym,
    'tools_logi("kernel base address: 0x%llx\\n", info->kernel_base);',
    'tools_logi("kernel base address: 0x%llx\\n", '
    '(unsigned long long)info->kernel_base);',
)

# SHA-1 update with an empty input is a no-op. Return before pointer arithmetic
# and memcpy so callers may safely pass a NULL/zero-length buffer.
replace_once(
    kp / "tools/lib/sha/sha1.c",
    "void sha1_update(SHA1_CTX *ctx, const uint8_t *data, size_t len) {\n"
    "    size_t i, j;\n",
    "void sha1_update(SHA1_CTX *ctx, const uint8_t *data, size_t len) {\n"
    "    size_t i, j;\n"
    "    if (!len) return;\n",
)

# kptools must reject truncated input instead of processing partially filled
# headers/buffers. Keep the helper local to the boot-image parser.
bootimg = kp / "tools/bootimg.c"
replace_once(
    bootimg,
    '_Static_assert(sizeof(struct avb_footer) == AVB_FOOTER_SIZE, "unexpected AVB footer layout");\n',
    '_Static_assert(sizeof(struct avb_footer) == AVB_FOOTER_SIZE, "unexpected AVB footer layout");\n'
    "\n"
    "static int read_exact_file(FILE *fp, void *buffer, size_t size)\n"
    "{\n"
    "    return fread(buffer, 1, size, fp) == size ? 0 : -1;\n"
    "}\n",
)
replace_count(
    bootimg,
    "    fread(&hdr, sizeof(hdr), 1, fp);\n",
    "    if (read_exact_file(fp, &hdr, sizeof(hdr))) {\n"
    "        fclose(fp);\n"
    "        return -2;\n"
    "    }\n",
    2,
)
replace_once(
    bootimg,
    "    fread(&hdr, sizeof(hdr), 1, f_orig);\n",
    "    if (read_exact_file(f_orig, &hdr, sizeof(hdr))) {\n"
    "        fclose(f_orig);\n"
    "        return -2;\n"
    "    }\n",
)
replace_once(
    bootimg,
    "    fseek(fp, kernel_offset, SEEK_SET);\n"
    "    fread(kernel_data, 1, hdr.kernel_size, fp);\n"
    "    fclose(fp);\n",
    "    if (fseek(fp, kernel_offset, SEEK_SET) != 0 ||\n"
    "        read_exact_file(fp, kernel_data, hdr.kernel_size)) {\n"
    "        free(kernel_data);\n"
    "        fclose(fp);\n"
    "        return -4;\n"
    "    }\n"
    "    fclose(fp);\n",
)
replace_once(
    bootimg,
    "    fseek(f_orig, 0, SEEK_END);\n"
    "    long total_size = ftell(f_orig);\n",
    "    if (fseek(f_orig, 0, SEEK_END) != 0) {\n"
    "        fclose(f_orig);\n"
    "        return -3;\n"
    "    }\n"
    "    long total_size = ftell(f_orig);\n"
    "    if (total_size < 0) {\n"
    "        fclose(f_orig);\n"
    "        return -3;\n"
    "    }\n",
)
replace_once(
    bootimg,
    "    uint8_t *old_k_full = malloc(hdr.kernel_size);\n"
    "    fseek(f_orig, page_size, SEEK_SET);\n"
    "    fread(old_k_full, 1, hdr.kernel_size, f_orig);\n",
    "    if (hdr.kernel_size < sizeof(compress_head)) {\n"
    "        fclose(f_orig);\n"
    "        return -4;\n"
    "    }\n"
    "    uint8_t *old_k_full = malloc(hdr.kernel_size);\n"
    "    if (!old_k_full) {\n"
    "        fclose(f_orig);\n"
    "        return -3;\n"
    "    }\n"
    "    if (fseek(f_orig, page_size, SEEK_SET) != 0 ||\n"
    "        read_exact_file(f_orig, old_k_full, hdr.kernel_size)) {\n"
    "        free(old_k_full);\n"
    "        fclose(f_orig);\n"
    "        return -4;\n"
    "    }\n",
)
replace_once(
    bootimg,
    "        rest_buf_tmp = calloc(1, rest_data_size);\n"
    "        fseek(f_orig, rest_data_offset, SEEK_SET);\n"
    "        fread(rest_buf_tmp, 1, rest_data_size-sizeof(avb), f_orig);\n",
    "        rest_buf_tmp = calloc(1, rest_data_size);\n"
    "        if (!rest_buf_tmp) {\n"
    "            free(compressed_buf);\n"
    "            free(extracted_dtb);\n"
    "            fclose(f_orig);\n"
    "            return -3;\n"
    "        }\n"
    "        if (fseek(f_orig, rest_data_offset, SEEK_SET) != 0 ||\n"
    "            read_exact_file(f_orig, rest_buf_tmp, rest_data_size - sizeof(avb))) {\n"
    "            free(rest_buf_tmp);\n"
    "            free(compressed_buf);\n"
    "            free(extracted_dtb);\n"
    "            fclose(f_orig);\n"
    "            return -4;\n"
    "        }\n",
)
replace_once(
    bootimg,
    "    fseek(f_new_k, 0, SEEK_END);\n"
    "    long raw_k_size = ftell(f_new_k);\n"
    "    fseek(f_new_k, 0, SEEK_SET);\n"
    "    uint8_t *raw_k_buf = malloc(raw_k_size);\n",
    "    if (fseek(f_new_k, 0, SEEK_END) != 0) {\n"
    "        fclose(f_new_k);\n"
    "        return -3;\n"
    "    }\n"
    "    long raw_k_size = ftell(f_new_k);\n"
    "    if (raw_k_size <= 0 || (uint64_t)raw_k_size > UINT32_MAX ||\n"
    "        fseek(f_new_k, 0, SEEK_SET) != 0) {\n"
    "        fclose(f_new_k);\n"
    "        return -3;\n"
    "    }\n"
    "    uint8_t *raw_k_buf = malloc((size_t)raw_k_size);\n",
)
replace_once(
    bootimg,
    "    fread(raw_k_buf, 1, raw_k_size, f_new_k);\n"
    "    fclose(f_new_k);\n",
    "    if (read_exact_file(f_new_k, raw_k_buf, (size_t)raw_k_size)) {\n"
    "        free(raw_k_buf);\n"
    "        fclose(f_new_k);\n"
    "        return -4;\n"
    "    }\n"
    "    fclose(f_new_k);\n",
)
replace_once(
    bootimg,
    "    fseek(fp, kernel_offset, SEEK_SET);\n"
    "    fread(compressed, 1, hdr.kernel_size, fp);\n"
    "    fclose(fp);\n",
    "    if (fseek(fp, kernel_offset, SEEK_SET) != 0 ||\n"
    "        read_exact_file(fp, compressed, hdr.kernel_size)) {\n"
    "        free(compressed);\n"
    "        fclose(fp);\n"
    "        return -4;\n"
    "    }\n"
    "    fclose(fp);\n",
)

# The generated DTC lexer retains a set-only version variable. Mark it as
# intentionally unused in both the checked-in generated C and its .l source.
replace_once(
    kernel / "scripts/dtc/dtc-lexer.lex.c",
    "static int dts_version = 1;",
    "static int dts_version __attribute__((unused)) = 1;",
)
replace_once(
    kernel / "scripts/dtc/dtc-lexer.l",
    "static int dts_version = 1;",
    "static int dts_version __attribute__((unused)) = 1;",
)

# These endian writers are initialized for symmetry with the reader table but
# are not referenced by the currently compiled sortextable paths.
sortextable = kernel / "scripts/sortextable.c"
replace_once(
    sortextable,
    "static void (*w8)(uint64_t, uint64_t *);",
    "static void (*w8)(uint64_t, uint64_t *) __attribute__((unused));",
)
replace_once(
    sortextable,
    "static void (*w2)(uint16_t, uint16_t *);",
    "static void (*w2)(uint16_t, uint16_t *) __attribute__((unused));",
)

# Split kpimg's writable data and executable text into non-W+X ELF LOAD
# segments. The copied flat kpimg byte layout and public entry symbols remain
# in the same address order.
linker = kp / "kernel/kpimg.lds"
replace_once(
    linker,
    "OUTPUT_ARCH(aarch64)\n",
    "OUTPUT_ARCH(aarch64)\n\n"
    "PHDRS\n"
    "{\n"
    "    setup_data PT_LOAD FLAGS(6);\n"
    "    setup_text PT_LOAD FLAGS(5);\n"
    "    map_data PT_LOAD FLAGS(6);\n"
    "    map_text PT_LOAD FLAGS(5);\n"
    "    kp_text PT_LOAD FLAGS(5);\n"
    "    kp_data PT_LOAD FLAGS(6);\n"
    "}\n",
)
replace_once(
    linker,
    "    .setup.data : {\n"
    "        _setup_start = .;\n"
    "        base/setup.o(.setup.header)\n"
    "        . = _setup_start + 64;\n"
    "        base/setup.o(.setup.preset)\n"
    "        base/setup.o(.setup.data)\n"
    "        . = _setup_start + 4K;\n"
    "    }\n",
    "    .setup.data : {\n"
    "        _setup_start = .;\n"
    "        base/setup.o(.setup.header)\n"
    "        . = _setup_start + 64;\n"
    "        base/setup.o(.setup.preset)\n"
    "        base/setup.o(.setup.data)\n"
    "        . = _setup_start + 4K;\n"
    "    } :setup_data\n",
)
replace_once(
    linker,
    "    .setup.text : {\n"
    "        base/setup1.o(.entry.text)\n"
    "        base/setup1.o(.text)\n"
    "        base/setup.o(.text)\n"
    "        _setup_end = .;\n"
    "    }\n",
    "    .setup.text : {\n"
    "        base/setup1.o(.entry.text)\n"
    "        base/setup1.o(.text)\n"
    "        base/setup.o(.text)\n"
    "        _setup_end = .;\n"
    "    } :setup_text\n",
)
replace_once(
    linker,
    "    .setup.map : {\n"
    "        _map_start = .;\n"
    "        base/map.o(.map.data)\n"
    "        base/map.o(.map.text)\n"
    "        base/map.o(.text)\n"
    "        base/map1.o(.text)\n"
    "        . = ALIGN(16);\n"
    "        _map_end = .;\n"
    "    }\n"
    "    ASSERT(SIZEOF(.setup.map) < 0x1000, \"Size too large of .setup.map!\")\n",
    "    .setup.map.data : {\n"
    "        _map_start = .;\n"
    "        base/map.o(.map.data)\n"
    "    } :map_data\n"
    "\n"
    "    .setup.map.text : {\n"
    "        base/map.o(.map.text)\n"
    "        base/map.o(.text)\n"
    "        base/map1.o(.text)\n"
    "        . = ALIGN(16);\n"
    "        _map_end = .;\n"
    "    } :map_text\n"
    "    ASSERT((_map_end - _map_start) < 0x1000, \"Size too large of .setup.map!\")\n",
)
replace_once(
    linker,
    "    .kp.text : {\n"
    "        _kp_text_start = .;\n",
    "    .kp.text : {\n"
    "        _kp_text_start = .;\n",
)
replace_once(
    linker,
    "        _kp_text_end = .;\n"
    "    }\n",
    "        _kp_text_end = .;\n"
    "    } :kp_text\n",
)
replace_once(
    linker,
    "        _kp_data_end = .;\n"
    "    }\n",
    "        _kp_data_end = .;\n"
    "    } :kp_data\n",
)

print("BUILD_WARNING_FIXES=APPLIED")

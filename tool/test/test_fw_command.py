"""Exercise fw in a host process without a board or a downloaded shell."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CC = shutil.which("cc") or shutil.which("gcc")

SHELL = r"""
#include <stddef.h>
typedef struct { char text[256]; size_t capacity; } nsshell_t;
typedef struct {
    const char *name, *description;
    int (*handler)(nsshell_t *, int, const char *const [], void *);
} nsshell_command_t;
size_t nsshell_write(nsshell_t *, const void *, size_t);
int nsshell_register_commands(const nsshell_command_t *, size_t);
void nsshell_unregister_commands(const nsshell_command_t *, size_t);
"""

HARNESS = r"""
#include <assert.h>
#include "fw.c"

static struct fly_update_info info;
static unsigned initialized, erases, tests, resets;
static nsshell_t terminal;
static const nsshell_command_t *registered;

int nsshell_register_commands(const nsshell_command_t *table, size_t count)
{
    assert(initialized && count == 1 && !strcmp(table->name, "fw"));
    registered = table;
    return 0;
}
void nsshell_unregister_commands(const nsshell_command_t *table, size_t count)
{
    assert(registered == table && count == 1);
    registered = NULL;
}
size_t nsshell_write(nsshell_t *shell, const void *data, size_t size)
{
    if (size > shell->capacity) size = shell->capacity;
    memcpy(shell->text, data, size);
    shell->text[size] = 0;
    return size;
}
void fly_update_init(void) { initialized++; info.major = 1; }
void fly_update_get_info(struct fly_update_info *out) { *out = info; }
int fly_update_begin(uint32_t total, const uint8_t digest[32])
{
    assert(digest[0] == 0xab && digest[31] == 0xef);
    erases++;
    info.state = FLY_DOWNLOADING;
    info.total = total;
    return FLY_OK;
}
int fly_update_write(uint32_t offset, const void *data, uint32_t length)
{
    assert(offset == 0 && length == 64);
    for (unsigned i = 0; i < length; ++i) assert(((const uint8_t *)data)[i] == i);
    info.received = length;
    return FLY_OK;
}
int fly_update_finish(void) { assert(info.state == FLY_DOWNLOADING); info.state = FLY_READY; return FLY_OK; }
int fly_update_request_test(void) { tests++; info.state = FLY_PENDING; return FLY_OK; }
int fly_update_abort(void) { info.state = FLY_IDLE; info.received = 0; return FLY_OK; }
void fly_update_reset(void) { assert(strstr(terminal.text, "reset OK")); resets++; }

#define SEND(expected, ...) do { \
    const char *args[] = {"fw", __VA_ARGS__}; \
    int rc = registered->handler(&terminal, sizeof(args)/sizeof(args[0]), args, NULL); \
    assert(rc == 0 && strstr(terminal.text, expected)); \
} while (0)

int main(void)
{
    assert(fw_init() == NS_OK);
    terminal.capacity = sizeof(terminal.text) - 1;
    SEND("@FW 7 0 status OK next=0 state=confirmed version=1.0.0+0\r\n", "status", "7", "0");
    SEND("@FW 0 0 status OK", "status");
    SEND("ERR", "status", "0");
    SEND("ERR", "stop", "0", "1");
    SEND("ERR", "abort", "junk");
    const char *sha = "ab000000000000000000000000000000000000000000000000000000000000EF";
    const char *block = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8gISIjJCUmJygpKissLS4vMDEyMzQ1Njc4OTo7PD0+Pw==";
    SEND("ERR", "begin", "-7", "1", "64", sha);
    SEND("ERR", "begin", "7", "4294967296", "64", sha);
    SEND("ERR", "begin", "7", "1", "64", "aa");
    SEND("OK next=0 state=downloading", "begin", "7", "1", "64", sha);
    SEND("ERR", "begin", "8", "2", "64", sha);
    SEND("ERR", "begin", "7", "2", "65", sha);
    SEND("ERR", "write", "8", "2", "0", block);
    SEND("ERR", "write", "7", "2", "0", "AA?=");
    SEND("ERR", "write", "7", "2", "0", "AB==");
    SEND("ERR", "write", "7", "2", "0", "AAA");
    SEND("ERR", "write", "7", "2", "0", "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA");
    SEND("OK next=64", "write", "7", "2", "0", block);
    SEND("OK next=64", "write", "7", "2", "0", block);
    SEND("OK next=64", "begin", "7", "3", "64", sha);
    assert(erases == 1);
    SEND("ERR", "finish", "8", "4");
    SEND("@FW 0 0 abort OK next=0 state=confirmed", "abort");
    SEND("ERR", "write", "7", "6", "0", block);
    SEND("OK", "begin", "8", "7", "64", sha);
    SEND("OK next=64", "write", "8", "8", "0", block);
    SEND("state=ready", "finish", "8", "9");
    SEND("state=ready", "finish", "8", "10");
    SEND("state=pending", "test", "8", "11");
    SEND("@FW 0 0 test OK", "test");
    SEND("ERR", "reset", "8", "13", "extra");
    assert(tests == 1 && resets == 0);
    terminal.capacity = 3;
    const char *args[] = {"fw", "reset", "8", "14"};
    assert(registered->handler(&terminal, 4, args, NULL) != 0 && resets == 0);
    terminal.capacity = sizeof(terminal.text) - 1;
    SEND("@FW 0 0 reset OK", "reset");
    assert(resets == 1);
    fw_deinit();
    assert(!registered);
}
"""


@unittest.skipUnless(CC, "host C compiler required")
class CommandTests(unittest.TestCase):
    def test_handler(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "nsshell").mkdir()
            (work / "nanosig").mkdir()
            (work / "nsshell/nanosig.h").write_text(SHELL, encoding="ascii")
            (work / "nanosig/nanosig_module.h").write_text(
                "#define ns_biz_module_export(a,b)\nenum { NS_OK, NS_E_INVAL };\n", encoding="ascii")
            (work / "test.c").write_text(HARNESS, encoding="ascii")
            binary = work / "test.exe"
            subprocess.run([CC, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", work,
                            "-I", ROOT / "templates/features/mcuboot", "-I", ROOT / "package/mcuboot-shell",
                            work / "test.c", "-o", binary], check=True)
            subprocess.run([binary], cwd=work, check=True)


if __name__ == "__main__":
    unittest.main()

"""用宿主编译器验证板级接口与 fw 命令，无需板卡或外部 Shell。"""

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

static board_boot_info_t boot = { .major = 1 };
static board_update_info_t info;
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
board_boot_state_t board_boot_get_state(void) { return boot.state; }
void board_boot_get_info(board_boot_info_t *out) { *out = boot; }
void board_update_init(void) { initialized++; }
board_update_state_t board_update_get_state(void) { return info.state; }
void board_update_get_info(board_update_info_t *out) { *out = info; }
board_fw_result_t board_update_begin(uint32_t total, const uint8_t digest[32])
{
    assert(digest[0] == 0xab && digest[31] == 0xef);
    erases++;
    info.state = BOARD_UPDATE_DOWNLOADING;
    info.total = total;
    return BOARD_FW_OK;
}
board_fw_result_t board_update_write(uint32_t offset, const void *data, uint32_t length)
{
    assert(offset == 0 && length == 64);
    for (unsigned i = 0; i < length; ++i) assert(((const uint8_t *)data)[i] == i);
    info.received = length;
    return BOARD_FW_OK;
}
board_fw_result_t board_update_finish(void)
{
    assert(info.state == BOARD_UPDATE_DOWNLOADING);
    info.state = BOARD_UPDATE_READY;
    return BOARD_FW_OK;
}
board_fw_result_t board_update_request_trial(void)
{
    assert(info.state == BOARD_UPDATE_READY);
    tests++;
    boot.state = BOARD_BOOT_PENDING;
    info.state = BOARD_UPDATE_IDLE;
    return BOARD_FW_OK;
}
board_fw_result_t board_update_abort(void)
{
    if (boot.state != BOARD_BOOT_NORMAL) return BOARD_FW_E_BUSY;
    info = (board_update_info_t){0};
    return BOARD_FW_OK;
}
void board_reset(void) { assert(strstr(terminal.text, "reset OK")); resets++; }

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
    SEND("ERR code=1", "status", "0");
    SEND("ERR", "stop", "0", "1");
    SEND("ERR", "abort", "junk");
    const char *sha = "ab000000000000000000000000000000000000000000000000000000000000EF";
    const char *block = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8gISIjJCUmJygpKissLS4vMDEyMzQ1Njc4OTo7PD0+Pw==";
    SEND("ERR", "begin", "-7", "1", "64", sha);
    SEND("ERR", "begin", "7", "4294967296", "64", sha);
    SEND("ERR", "begin", "7", "1", "64", "aa");
    SEND("OK next=0 state=downloading", "begin", "7", "1", "64", sha);
    SEND("ERR code=2", "begin", "8", "2", "64", sha);
    SEND("ERR", "begin", "7", "2", "65", sha);
    SEND("ERR code=4", "write", "8", "2", "0", block);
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
    SEND("next=64 state=pending", "test", "8", "11");
    SEND("@FW 0 0 test OK next=64 state=pending", "test");
    SEND("ERR code=2", "abort");
    boot.state = BOARD_BOOT_TRIAL;
    boot.major = 2;
    info = (board_update_info_t){0};
    SEND("state=trial version=2.0.0+0", "status");
    SEND("ERR code=2", "abort");
    boot.state = BOARD_BOOT_NORMAL;
    SEND("state=confirmed version=2.0.0+0", "status");
    boot.state = BOARD_BOOT_ERROR;
    SEND("state=error", "status");
    boot.state = BOARD_BOOT_NORMAL;
    info.state = BOARD_UPDATE_ERROR;
    SEND("state=error", "status");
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
    def test_boot_without_receiver(self):
        """关闭接收器时，启动接口仍独立可用，接收函数不应有声明。"""
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "autoconf.h").write_text("", encoding="ascii")
            source = """#include <board/boot.h>
#include <board/update.h>

board_fw_result_t confirm(void) { return board_boot_confirm(); }
"""
            command = [CC, "-std=c11", "-Werror", "-I", work, "-I", ROOT / "templates/boards/shared/boot-api/include",
                       "-x", "c", "-fsyntax-only", "-"]
            subprocess.run(command, input=source, text=True, check=True)
            result = subprocess.run(command, input=source + "void receive(void) { board_update_init(); }",
                                    text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("board_update_init", result.stderr)

    def test_handler(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            (work / "nsshell").mkdir()
            (work / "nanosig").mkdir()
            (work / "nsshell/nanosig.h").write_text(SHELL, encoding="ascii")
            (work / "nanosig/nanosig_module.h").write_text(
                "#define ns_biz_module_export(a,b)\nenum { NS_OK, NS_E_INVAL };\n", encoding="ascii")
            (work / "autoconf.h").write_text("#define CONFIG_BOARD_UPDATE 1\n", encoding="ascii")
            (work / "test.c").write_text(HARNESS, encoding="ascii")
            binary = work / "test.exe"
            subprocess.run([CC, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", work,
                            "-I", ROOT / "templates/boards/shared/boot-api/include",
                            "-I", ROOT / "templates/boards/shared/board-api/include",
                            "-I", ROOT / "packages/mcuboot-shell",
                            work / "test.c", "-o", binary], check=True)
            subprocess.run([binary], cwd=work, check=True)


if __name__ == "__main__":
    unittest.main()

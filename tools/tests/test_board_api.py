"""验证 MCU 板级日志的返回值和 FRDM 的 SysTick 检查。"""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_standalone_projects as standalone


TEMPLATES = Path(__file__).resolve().parents[2] / "templates"
BOARD_API = TEMPLATES / "boards/shared/board-api"
CC = shutil.which("cc") or shutil.which("gcc")

LOG_TEST = r"""
#include <board/log.h>
#include <assert.h>
#include <string.h>

#ifdef BOARD_LOG_HAS_SINK
#include "SEGGER_RTT.h"

static unsigned calls;

unsigned SEGGER_RTT_Write(unsigned channel, const void *data, unsigned size)
{
    ++calls;
    assert(channel == 0 && size == 3 && memcmp(data, "abc", 3) == 0);
    return 2;
}
#endif

int main(void)
{
    assert(board_log_write_str(NULL) == 0);
    assert(board_log_write_str("") == 0);
    assert(board_log_write(NULL, 3) == 0);
    assert(board_log_write("abc", 0) == 0);
#ifdef BOARD_LOG_HAS_SINK
    assert(board_log_write_str("abc") == 2);
    assert(calls == 1);
#else
    assert(board_log_write_str("abc") == 0);
    assert(board_log_write("abc", 3) == 0);
#endif
    return 0;
}
"""


class BoardApiTests(unittest.TestCase):
    @unittest.skipUnless(CC, "Native C compiler unavailable")
    def test_time_api_only_for_baremetal(self):
        include = TEMPLATES / "boards/shared/cortex-m-timebase/include"
        with tempfile.TemporaryDirectory() as folder:
            for scheduler in ("NONE", "FREERTOS"):
                with self.subTest(scheduler=scheduler):
                    (Path(folder) / "autoconf.h").write_text(
                        f"#define CONFIG_PACKAGE_SCHEDULER_{scheduler} 1\n", encoding="utf-8")
                    header = subprocess.check_output(
                        [CC, "-E", "-I", folder, "-I", include, "-x", "c", "-"],
                        input="#include <board/time.h>\n", text=True)
                    for name in ("board_time_init", "board_time_now_us"):
                        self.assertEqual(name in header, scheduler == "NONE")

    @unittest.skipUnless(CC, "Native C compiler unavailable")
    def test_log_returns_accepted_byte_count(self):
        """空后端返回零，选用 RTT 时透传短写结果且不重试。"""
        with tempfile.TemporaryDirectory(prefix="fly board log ") as directory:
            root = Path(directory)
            executable = root / "log-test.exe"
            (root / "SEGGER_RTT.h").write_text(
                "unsigned SEGGER_RTT_Write(unsigned, const void *, unsigned);\n", encoding="utf-8")
            for rtt in (False, True):
                with self.subTest(rtt=rtt):
                    flags = ["-DBOARD_LOG_HAS_SINK=1", TEMPLATES / "logging/rtt/sink.c"] if rtt else []
                    subprocess.run([CC, "-std=c11", *flags, "-I", root, "-I", BOARD_API / "include",
                                    BOARD_API / "log.c", "-x", "c", "-", "-o", executable],
                                   input=LOG_TEST, text=True, check=True)
                    subprocess.run([executable], check=True, timeout=10)

    @unittest.skipUnless(CC, "Native C compiler unavailable")
    def test_trial_retries_after_one_shot_interrupt_before_sleep(self):
        """在自检取样后注入唯一一次 IRQ，异常返回留下事件，但不再有待处理中断。"""
        with tempfile.TemporaryDirectory(prefix="fly boot wake ") as directory:
            root = Path(directory)
            executable = root / "wake-test.exe"
            (root / "autoconf.h").write_text("#define CONFIG_BOARD_BOOT 1\n", encoding="utf-8")
            (root / "clock_config.h").write_text(
                "void BOARD_InitBootClocks(void); void __WFI(void); void __WFE(void);\n", encoding="utf-8")
            subprocess.run([CC, "-std=c11", "-I", root, "-I", BOARD_API / "include",
                            "-I", TEMPLATES / "boards/shared/boot-api/include",
                            TEMPLATES / "apps/baremetal/app/boot_main.c",
                            TEMPLATES / "boards/frdm-mcxn947-core0/board.c",
                            BOARD_API / "log.c", "-x", "c", "-", "-o", executable], check=True, text=True,
                           input=r"""
#include <board/boot.h>
#include <stdlib.h>
static unsigned attempts;
static bool event;

void BOARD_InitBootClocks(void) {}
board_boot_state_t board_boot_get_state(void) { return BOARD_BOOT_TRIAL; }

board_fw_result_t board_boot_confirm(void)
{
    if (++attempts == 1) {
        event = true; /* IRQ 已执行完毕，自检仍返回之前读到的未就绪状态。 */
        return BOARD_FW_E_SELF_TEST;
    }
    return BOARD_FW_OK;
}

void __WFE(void)
{
    if (!event) exit(2);
    event = false;
}

void __WFI(void)
{
    /* 确认成功后才应回到普通空闲路径。 */
    exit(attempts == 2 && !event ? 0 : 1);
}
""")
            subprocess.run([executable], check=True, timeout=5)

    def test_only_plain_baremetal_accepts_weak_systick(self):
        """处理函数缺失时，启动文件中的弱实现仍能让链接成功。"""
        with tempfile.TemporaryDirectory(prefix="fly board irq ") as directory:
            project = Path(directory)
            build = project / "build/cmake"
            build.mkdir(parents=True)
            (build / "CMakeCache.txt").write_text("CMAKE_NM:INTERNAL=nm\n", encoding="utf-8")
            for template in standalone.FRDM_SMOKES:
                with self.subTest(template=template):
                    symbols = ["board_init", "board_idle", "board_log_write_str"]
                    sources = ["app/main.c", "board/reset.c"]
                    if template == "baremetal-nanosig":
                        symbols.extend(["board_time_init", "board_time_now_us"])
                    if template != "freertos-nanosig":
                        sources.append("board/time.c")
                    commands = [{"directory": str(project), "file": source} for source in sources]
                    (build / "compile_commands.json").write_text(json.dumps(commands), encoding="utf-8")
                    output = "".join(f"00000100 T {symbol}\n" for symbol in symbols)
                    with patch.object(standalone, "run", return_value=output + "00000200 W SysTick_Handler\n"):
                        if template == "baremetal":
                            standalone.check_frdm_board_api(project, template, rtt=False)
                        else:
                            with self.assertRaisesRegex(RuntimeError, "strong SysTick_Handler"):
                                standalone.check_frdm_board_api(project, template, rtt=False)

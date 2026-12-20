#include <board/bootloader.h>

int main(void)
{
    /* 在这里添加启动逻辑。BOOT 不执行 APP 的板卡初始化。 */
    board_boot_run();
}

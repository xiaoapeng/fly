#pragma once

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief 从 BOOT 主函数进入 MCUboot，处理升级或回滚并校验主槽镜像。
 *
 * 校验成功后跳转至 APP，失败时停机。此函数不返回。
 */
__attribute__((noreturn)) void board_boot_run(void);

#ifdef __cplusplus
}
#endif

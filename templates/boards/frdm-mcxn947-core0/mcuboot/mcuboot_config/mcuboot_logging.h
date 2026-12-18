#pragma once
#ifdef FLY_BOOT_SILENT
#define MCUBOOT_LOG_ERR(...) ((void)0)
#else
void boot_log_upstream_error(const char *function);
#define MCUBOOT_LOG_ERR(...) boot_log_upstream_error(__func__)
#endif
#define MCUBOOT_LOG_WRN(...) ((void)0)
#define MCUBOOT_LOG_INF(...) ((void)0)
#define MCUBOOT_LOG_DBG(...) ((void)0)
#define MCUBOOT_LOG_SIM(...) ((void)0)
#define MCUBOOT_LOG_MODULE_DECLARE(module)
#define MCUBOOT_LOG_MODULE_REGISTER(module)

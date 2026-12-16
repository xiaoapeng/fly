/**
 * @file fw.c
 * @brief 将串行的 fw 命令映射到板级启动和固件接收接口。
 */

#include <board/board.h>
#include <board/boot.h>
#include <board/update.h>
#include <nanosig/nanosig_module.h>
#include <nsshell/nanosig.h>
#include <stdio.h>
#include <string.h>

/* 应用循环串行处理命令。session 标识传输，seq 关联应答，板级接收器核对重复写入。 */
static struct {
    bool active;
    uint32_t session;
    uint8_t digest[32];
} transfer;

static bool decimal(const char *text, uint32_t *result)
{
    uint32_t value = 0;
    if (!*text) return false;
    while (*text) {
        unsigned digit = (unsigned)(*text++ - '0');
        if (digit > 9 || value > (UINT32_MAX - digit) / 10) return false;
        value = value * 10 + digit;
    }
    *result = value;
    return true;
}

static bool sha256_hex(const char *text, uint8_t digest[32])
{
    if (strlen(text) != 64) return false;
    for (unsigned i = 0; i < 64; i++) {
        char c = text[i];
        uint8_t nibble;
        if (c >= '0' && c <= '9') nibble = (uint8_t)(c - '0');
        else if (c >= 'a' && c <= 'f') nibble = (uint8_t)(c - 'a' + 10);
        else if (c >= 'A' && c <= 'F') nibble = (uint8_t)(c - 'A' + 10);
        else return false;
        if (i % 2) digest[i / 2] |= nibble;
        else digest[i / 2] = (uint8_t)(nibble << 4);
    }
    return true;
}

/* 64 字节编码成 88 个字符，为命令头留出空间。拒绝多余填充、非零填充位和残组。 */
#define BLOCK_SIZE 64u
static unsigned decode_block(const char *text, uint8_t data[BLOCK_SIZE])
{
    static const char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    size_t length = strlen(text);
    if (!length || length > 88 || length % 4) return 0;
    unsigned bytes = 0, bits = 0, value = 0;
    while (*text && *text != '=') {
        const char *digit = strchr(alphabet, *text++);
        if (!digit) return 0;
        value = (value << 6) | (unsigned)(digit - alphabet);
        bits += 6;
        if (bits >= 8) {
            if (bytes == BLOCK_SIZE) return 0;
            bits -= 8;
            data[bytes++] = (uint8_t)(value >> bits);
        }
    }
    if (bits > 4 || (value & ((1u << bits) - 1))) return 0;
    const char *padding = bits == 4 ? "==" : bits == 2 ? "=" : "";
    return strcmp(text, padding) == 0 ? bytes : 0;
}

static board_fw_result_t begin(uint32_t session, const char *size, const char *sha)
{
    uint32_t total;
    uint8_t digest[32];
    if (!decimal(size, &total) || !sha256_hex(sha, digest)) return BOARD_FW_E_ARGUMENT;
    if (transfer.active) {
        if (session != transfer.session) return BOARD_FW_E_BUSY;
        board_update_info_t info;
        board_update_get_info(&info);
        if (info.total != total || memcmp(transfer.digest, digest, sizeof(digest))) return BOARD_FW_E_CONFLICT;
        return info.state == BOARD_UPDATE_DOWNLOADING ? BOARD_FW_OK : BOARD_FW_E_STATE;
    }
    board_fw_result_t result = board_update_begin(total, digest);
    if (result == BOARD_FW_OK) {
        transfer.active = true;
        transfer.session = session;
        memcpy(transfer.digest, digest, sizeof(digest));
    }
    return result;
}

static board_fw_result_t execute(const char *op, uint32_t session, int argc, const char *const argv[])
{
    if (!strcmp(op, "begin")) return argc == 6 ? begin(session, argv[4], argv[5]) : BOARD_FW_E_ARGUMENT;
    if (!strcmp(op, "write")) {
        uint32_t offset;
        uint8_t data[BLOCK_SIZE];
        if (argc != 6 || !decimal(argv[4], &offset)) return BOARD_FW_E_ARGUMENT;
        unsigned length = decode_block(argv[5], data);
        if (!length) return BOARD_FW_E_ARGUMENT;
        if (!transfer.active || session != transfer.session) return BOARD_FW_E_CONFLICT;
        return board_update_write(offset, data, length);
    }
    if (argc != 4 && argc != 2) return BOARD_FW_E_ARGUMENT;
    if (!strcmp(op, "status") || !strcmp(op, "reset")) return BOARD_FW_OK;
    if (!strcmp(op, "abort")) {
        board_fw_result_t result = board_update_abort();
        if (result == BOARD_FW_OK) transfer.active = false;
        return result;
    }
    if (!strcmp(op, "finish")) {
        if (!transfer.active || session != transfer.session) return BOARD_FW_E_CONFLICT;
        return board_update_get_state() == BOARD_UPDATE_READY ? BOARD_FW_OK : board_update_finish();
    }
    if (!strcmp(op, "test")) {
        board_fw_result_t result = board_boot_get_state() == BOARD_BOOT_PENDING
            ? BOARD_FW_OK : board_update_request_trial();
        if (result == BOARD_FW_OK) transfer.active = false;
        return result;
    }
    return BOARD_FW_E_ARGUMENT;
}

/* fw 协议只有一个状态字段，安装和试运行状态优先于接收进度。 */
static const char *status_name(board_boot_state_t boot, board_update_state_t update)
{
    switch (boot) {
    case BOARD_BOOT_PENDING: return "pending";
    case BOARD_BOOT_TRIAL: return "trial";
    case BOARD_BOOT_NORMAL: break;
    default: return "error";
    }
    switch (update) {
    case BOARD_UPDATE_IDLE: return "confirmed";
    case BOARD_UPDATE_DOWNLOADING: return "downloading";
    case BOARD_UPDATE_READY: return "ready";
    default: return "error";
    }
}

static int cmd_fw(nsshell_t *shell, int argc, const char *const argv[], void *context)
{
    (void)context;
    uint32_t session = 0, seq = 0;
    const char *op = argc > 1 ? argv[1] : "invalid";
    if (!*op || strlen(op) > 8 || strspn(op, "abcdefghijklmnopqrstuvwxyz") != strlen(op)) op = "invalid";
    board_fw_result_t result = BOARD_FW_E_ARGUMENT;
    bool manual = argc == 2 && (!strcmp(op, "status") || !strcmp(op, "test") ||
                                !strcmp(op, "reset") || !strcmp(op, "abort"));
    if (manual || (argc >= 4 && decimal(argv[2], &session) && decimal(argv[3], &seq))) {
        result = execute(op, session, argc, argv);
    }
    char reply[192];
    int length;
    if (result == BOARD_FW_OK) {
        board_boot_info_t boot;
        board_update_info_t info;
        board_boot_get_info(&boot);
        board_update_get_info(&info);
        length = snprintf(reply, sizeof(reply),
                          "\r\n@FW %lu %lu %s OK next=%lu state=%s version=%lu.%lu.%lu+%lu\r\n",
                          (unsigned long)session, (unsigned long)seq, op, (unsigned long)info.received,
                          status_name(boot.state, info.state), (unsigned long)boot.major,
                          (unsigned long)boot.minor, (unsigned long)boot.revision, (unsigned long)boot.build);
    } else {
        length = snprintf(reply, sizeof(reply), "\r\n@FW %lu %lu %s ERR code=%d\r\n",
                          (unsigned long)session, (unsigned long)seq, op, (int)result);
    }
    if (length <= 0 || (size_t)length >= sizeof(reply) ||
        nsshell_write(shell, reply, (size_t)length) != (size_t)length) return -1;
    if (result == BOARD_FW_OK && !strcmp(op, "reset")) board_reset();
    return 0;
}

static const nsshell_command_t commands[] = {
    {
        .name = "fw",
        .description = "status|test|reset|abort [SESSION SEQ] or begin|write|finish SESSION SEQ [args]",
        .handler = cmd_fw,
    }
};

static int fw_init(void)
{
    transfer.active = false;
    board_update_init();
    return nsshell_register_commands(commands, 1) == 0 ? NS_OK : NS_E_INVAL;
}

static void fw_deinit(void)
{
    nsshell_unregister_commands(commands, 1);
}

ns_biz_module_export(fw_init, fw_deinit);

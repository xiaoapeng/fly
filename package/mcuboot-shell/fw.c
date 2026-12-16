#include <fly_update.h>
#include <nanosig/nanosig_module.h>
#include <nsshell/nanosig.h>
#include <stdio.h>
#include <string.h>

/* The application loop serializes commands. Session identifies a transfer,
 * seq correlates replies. The backend checks duplicate writes against flash. */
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

/* 64 bytes encode to 88 characters, leaving room for the command header.
 * Reject extra padding, nonzero pad bits and partial groups. */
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

static int begin(uint32_t session, const char *size, const char *sha)
{
    uint32_t total;
    uint8_t digest[32];
    if (!decimal(size, &total) || !sha256_hex(sha, digest)) return FLY_ARGUMENT;
    if (transfer.active) {
        if (session != transfer.session) return FLY_BUSY;
        struct fly_update_info info;
        fly_update_get_info(&info);
        if (info.total != total || memcmp(transfer.digest, digest, sizeof(digest))) return FLY_CONFLICT;
        return info.state == FLY_DOWNLOADING ? FLY_OK : FLY_STATE;
    }
    int result = fly_update_begin(total, digest);
    if (result == FLY_OK) {
        transfer.active = true;
        transfer.session = session;
        memcpy(transfer.digest, digest, sizeof(digest));
    }
    return result;
}

static int execute(const char *op, uint32_t session, int argc, const char *const argv[])
{
    if (!strcmp(op, "begin")) return argc == 6 ? begin(session, argv[4], argv[5]) : FLY_ARGUMENT;
    if (!strcmp(op, "write")) {
        uint32_t offset;
        uint8_t data[BLOCK_SIZE];
        if (argc != 6 || !decimal(argv[4], &offset)) return FLY_ARGUMENT;
        unsigned length = decode_block(argv[5], data);
        if (!length) return FLY_ARGUMENT;
        if (!transfer.active || session != transfer.session) return FLY_CONFLICT;
        return fly_update_write(offset, data, length);
    }
    if (argc != 4 && argc != 2) return FLY_ARGUMENT;
    if (!strcmp(op, "status") || !strcmp(op, "reset")) return FLY_OK;
    if (!strcmp(op, "abort")) {
        int result = fly_update_abort();
        if (result == FLY_OK) transfer.active = false;
        return result;
    }
    struct fly_update_info info;
    fly_update_get_info(&info);
    if (!strcmp(op, "finish")) {
        if (!transfer.active || session != transfer.session) return FLY_CONFLICT;
        return info.state == FLY_READY ? FLY_OK : fly_update_finish();
    }
    if (!strcmp(op, "test")) {
        int result = info.state == FLY_PENDING ? FLY_OK : fly_update_request_test();
        if (result == FLY_OK) transfer.active = false;
        return result;
    }
    return FLY_ARGUMENT;
}

static int cmd_fw(nsshell_t *shell, int argc, const char *const argv[], void *context)
{
    (void)context;
    static const char *const states[] = {
        [FLY_IDLE] = "confirmed", [FLY_DOWNLOADING] = "downloading", [FLY_READY] = "ready",
        [FLY_PENDING] = "pending", [FLY_TRIAL] = "trial", [FLY_ERROR] = "error"
    };
    uint32_t session = 0, seq = 0;
    const char *op = argc > 1 ? argv[1] : "invalid";
    if (!*op || strlen(op) > 8 || strspn(op, "abcdefghijklmnopqrstuvwxyz") != strlen(op)) op = "invalid";
    int result = FLY_ARGUMENT;
    bool manual = argc == 2 && (!strcmp(op, "status") || !strcmp(op, "test") ||
                                !strcmp(op, "reset") || !strcmp(op, "abort"));
    if (manual || (argc >= 4 && decimal(argv[2], &session) && decimal(argv[3], &seq))) {
        result = execute(op, session, argc, argv);
    }
    char reply[192];
    int length;
    if (result == FLY_OK) {
        struct fly_update_info info;
        fly_update_get_info(&info);
        length = snprintf(reply, sizeof(reply),
                          "\r\n@FW %lu %lu %s OK next=%lu state=%s version=%lu.%lu.%lu+%lu\r\n",
                          (unsigned long)session, (unsigned long)seq, op, (unsigned long)info.received,
                          states[info.state], (unsigned long)info.major, (unsigned long)info.minor,
                          (unsigned long)info.revision, (unsigned long)info.build);
    } else {
        length = snprintf(reply, sizeof(reply), "\r\n@FW %lu %lu %s ERR code=%d\r\n",
                          (unsigned long)session, (unsigned long)seq, op, result);
    }
    if (length <= 0 || (size_t)length >= sizeof(reply) ||
        nsshell_write(shell, reply, (size_t)length) != (size_t)length) return -1;
    if (result == FLY_OK && !strcmp(op, "reset")) fly_update_reset();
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
    fly_update_init();
    return nsshell_register_commands(commands, 1) == 0 ? NS_OK : NS_E_INVAL;
}

static void fw_deinit(void)
{
    nsshell_unregister_commands(commands, 1);
}

ns_biz_module_export(fw_init, fw_deinit);

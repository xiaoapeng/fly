#include <nanosig/nanosig_loop.h>
#include <nanosig/nanosig_module.h>
#include <nsshell/nanosig.h>
#include <nsshell/rtt.h>

static nsshell_t console;
static nsshell_nanosig_t input;

static void console_deinit(void)
{
    (void)nsshell_nanosig_deinit(&input);
}

static int console_init(void)
{
    ns_loop_t *loop = ns_loop_get_default();
    if (!loop) return NS_E_NO_LOOP;
    if (nsshell_init(&console, NULL, nsshell_rtt_write, NULL, NULL)) return NS_E_INVAL;

    int status = nsshell_nanosig_init(&input, loop, &console, nsshell_rtt_read, NULL, 1000u);
    if (status != NS_OK) return status;
    status = nsshell_nanosig_start(&input);
    if (status != NS_OK) {
        console_deinit();
        return status;
    }
    nsshell_prompt(&console);
    return NS_OK;
}

ns_mid_module_export(console_init, console_deinit);

#include "bootutil/sign_key.h"
static const uint8_t pub[] = {
#include <trusted_key.inc>
};
static const unsigned int pub_len = sizeof(pub);
const struct bootutil_key bootutil_keys[] = {{pub, &pub_len}};
const int bootutil_key_cnt = 1;

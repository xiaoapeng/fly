/* 在编译时检查实际目标，切换架构或编译选项后仍然生效。 */
#if !defined(__aarch64__) && !defined(__arm64__)
#error "This application requires an Arm64 compiler."
#endif

_Static_assert(sizeof(void *) == 8, "This target requires a 64-bit ABI.");

include("${FLY_TOP_DIR}/cmake/fetch_git_project.cmake")

# The QORC reset code and EOS S3 vectors retain their original ARM notices.
fly_fetch_git_project(quicklogic-qorc-sdk
    GIT_REPOSITORY https://github.com/QuickLogic-Corp/qorc-sdk.git
    GIT_TAG d61d064146c0ee927aa12b088b3bbbce60615f4d
    SPARSE_PATHS HAL/startup
    SOURCE_DIR_VAR qorc_dir
)

add_library(arch-quicklogic-eos-s3 OBJECT EXCLUDE_FROM_ALL)
fly_apply_project_warnings(arch-quicklogic-eos-s3 system.c)
# 加载器直接读取 SRAM 首地址。显式引用 QORC 向量表，防止 LTO 在链接脚本 KEEP 前将其移除。
target_link_options(arch-quicklogic-eos-s3 INTERFACE "LINKER:-u,__Vectors")
target_compile_definitions(arch-quicklogic-eos-s3 PRIVATE __STARTUP_CLEAR_BSS)
target_sources(arch-quicklogic-eos-s3 PRIVATE
    "${qorc_dir}/HAL/startup/startup_EOSS3B_GCC.c"
    "${qorc_dir}/HAL/startup/vectors_CM4F_gcc.c"
    "${CMAKE_CURRENT_LIST_DIR}/system.c"
)

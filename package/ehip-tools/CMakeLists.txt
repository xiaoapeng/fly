cmake_minimum_required(VERSION 3.10)

if(CONFIG_PACKAGE_EHIP_TOOLS)

include("${FLY_TOP_DIR}/cmake/fetch_git_project.cmake")

message("Fetching ehip-tools...")

fly_fetch_git_project(
    ehip-tools
    DEEP_CLONE     ON
    AUTO_UPDATE    OFF
    GIT_REPOSITORY https://github.com/xiaoapeng/ehip-tools.git
    GIT_TAG        59333066cd9fa23e314d33b99f518818544757d9
)

fly_add_git_project_subdirectory(ehip-tools)
fly_register_package_library(ehip-tools)

endif()

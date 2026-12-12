cmake_minimum_required(VERSION 3.10)

if(CONFIG_PACKAGE_ARGUMENT_PARSER)

include("${FLY_TOP_DIR}/cmake/fetch_git_project.cmake")

message("Fetching ehshell...")

fly_fetch_git_project(
    argparse
    DEEP_CLONE     ON
    AUTO_UPDATE    OFF
    GIT_REPOSITORY https://github.com/xiaoapeng/argparse.git
    GIT_TAG        12d59318bcf64e2b622ec9feea5afc09bf0112b7
)

fly_add_git_project_subdirectory(argparse)
fly_register_package_library(argparse)

endif()

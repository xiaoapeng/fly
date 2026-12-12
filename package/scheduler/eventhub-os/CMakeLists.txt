cmake_minimum_required(VERSION 3.10)

if(CONFIG_PACKAGE_SCHEDULER_EVENTHUB_OS)

include("${FLY_TOP_DIR}/cmake/fetch_git_project.cmake")

message("Fetching eventhub_os...")

fly_fetch_git_project(
    eventhub
    DEEP_CLONE     ON
    AUTO_UPDATE    OFF
    GIT_REPOSITORY https://github.com/xiaoapeng/eventhub_os.git
    GIT_TAG        96916a7b20749fd3776af069a8cbd8715118cfde
)

fly_add_git_project_subdirectory(eventhub)
fly_register_package_library(eventhub)
fly_register_package_library(eventhub-components)

endif()

# Attach the SDK to the application after project() enables its languages.
if(FLY_TOOLCHAIN_SYSTEM_NAME)
    set(CMAKE_SYSTEM_NAME "${FLY_TOOLCHAIN_SYSTEM_NAME}")
endif()
if(NOT CMAKE_CONFIGURATION_TYPES AND NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

include("${FLY_TOP_DIR}/cmake/env.cmake")
include("${FLY_TOP_DIR}/cmake/package.cmake")
include("${FLY_TOP_DIR}/cmake/firmware-image.cmake")
include("${FLY_TOP_DIR}/cmake/git-status.cmake")

_fly_configure_architecture()
include_directories("${FLY_CONFIG_DIR}")

add_subdirectory("${FLY_TOP_DIR}/arch" "${CMAKE_CURRENT_BINARY_DIR}/arch")
add_subdirectory("${FLY_TOP_DIR}/packages" "${CMAKE_CURRENT_BINARY_DIR}/packages")

add_custom_target(package_update_all DEPENDS ${FLY_ALL_PACKAGE_UPDATE_TARGETS_LIST})

set(MERGED_INFO_FILE "${CMAKE_BINARY_DIR}/package_build/all_package_info.txt")
file(WRITE "${MERGED_INFO_FILE}" "")
foreach(file IN LISTS FLY_ALL_PACKAGE_INFO_FILE_LIST)
    file(READ "${file}" CONTENT)
    file(APPEND "${MERGED_INFO_FILE}" "${CONTENT}\n")
endforeach()

add_custom_target(package_update_show_list
    COMMAND ${CMAKE_COMMAND} -E cat "${MERGED_INFO_FILE}"
    VERBATIM
)

include("${FLY_TOP_DIR}/cmake/application.cmake")

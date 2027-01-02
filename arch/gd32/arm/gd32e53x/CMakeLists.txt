add_library(arch-gd32e53x OBJECT EXCLUDE_FROM_ALL startup.c)
fly_apply_project_warnings(arch-gd32e53x startup.c)
target_include_directories(arch-gd32e53x PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}/include")
target_compile_options(arch-gd32e53x PRIVATE -mgeneral-regs-only)
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
    "${CMAKE_CURRENT_LIST_DIR}/Kconfig.firmware-releases")

if(CONFIG_ARCH_VENDOR_ARCHIVE_STARTUP_ONLY)
    include("${FLY_TOP_DIR}/cmake/fetch_git_project.cmake")
    fly_fetch_git_project(arm-cmsis5
        GIT_REPOSITORY https://github.com/ARM-software/CMSIS_5.git
        GIT_TAG 2b7495b8535bdcb306dac29b9ded4cfb679d7e5c
        SOURCE_DIR_VAR cmsis
    )
    target_include_directories(arch-gd32e53x SYSTEM PUBLIC "${cmsis}/CMSIS/Core/Include")
else()
    include("${FLY_TOP_DIR}/cmake/fetch_source_archive.cmake")
    fly_fetch_source_archive(release_archive
        "${CONFIG_ARCH_VENDOR_ARCHIVE_URL}" "${CONFIG_ARCH_VENDOR_ARCHIVE_SHA256}" CACHED_ONLY)
    fly_fetch_source_archive(firmware_directory
        "${release_archive}/${CONFIG_ARCH_GD32E53X_FIRMWARE_INNER_ARCHIVE}"
        "${CONFIG_ARCH_GD32E53X_FIRMWARE_INNER_SHA256}")

    set(gd32e53x_firmware "${firmware_directory}/${CONFIG_ARCH_GD32E53X_FIRMWARE_SUBDIRECTORY}")
    if(NOT IS_DIRECTORY "${gd32e53x_firmware}/Firmware")
        message(FATAL_ERROR "GD32E53x: the pinned release is missing its Firmware directory.")
    endif()
    set(firmware "${gd32e53x_firmware}/Firmware")
    set(libopt_dir "${CMAKE_CURRENT_BINARY_DIR}/include")
    configure_file("${gd32e53x_firmware}/Template/gd32e53x_libopt.h"
        "${libopt_dir}/gd32e53x_libopt.h" COPYONLY)
    target_compile_definitions(arch-gd32e53x PUBLIC GD32E53X)
    target_include_directories(arch-gd32e53x SYSTEM PUBLIC
        "${firmware}/CMSIS"
        "${firmware}/CMSIS/GD/GD32E53x/Include"
        "${firmware}/GD32E53x_standard_peripheral/Include"
        "${libopt_dir}"
    )
    set_property(TARGET arch-gd32e53x PROPERTY FLY_VENDOR_SOURCE_DIR "${gd32e53x_firmware}")
    message(STATUS "${CONFIG_ARCH_VENDOR_ARCHIVE_LABEL}: ${gd32e53x_firmware}")
endif()

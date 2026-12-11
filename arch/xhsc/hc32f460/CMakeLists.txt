include("${FLY_TOP_DIR}/cmake/fetch_source_archive.cmake")

# XHSC HC32F460 DDL 3.3.0 (BSD-3-Clause).
fly_fetch_source_archive(hc32_release
    "https://oss-nc-beijing-2.cecloudcs.com/doc-hc/HC32F460_DDL_Rev3.3.0.zip"
    "b3bb8f5e736cc9986fcfe0edd51d713a48e1296441c12a9d891171b515718040")
set(hc32_source "${hc32_release}/HC32F460_DDL_Rev3.3.0")
set(cmsis "${hc32_source}/drivers/cmsis")
set(device "${cmsis}/Device/HDSC/hc32f4xx")
set(ddl "${hc32_source}/drivers/hc32_ll_driver")

# Run SystemInit and synchronize its FPU configuration before constructors.
# Keep the rest of the pinned vendor reset code in a build-local copy.
set(vendor_startup "${device}/Source/GCC/startup_hc32f460.S")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${vendor_startup}")
file(READ "${vendor_startup}" startup)
string(REPLACE [=[                /* Call static constructors */
                bl          __libc_init_array
                /* Call the clock system initialization function. */
                bl          SystemInit]=] [=[                /* Call the clock system initialization function. */
                bl          SystemInit
                dsb
                isb
                /* Call static constructors */
                bl          __libc_init_array]=] startup_fixed "${startup}")
if(startup_fixed STREQUAL startup)
    message(FATAL_ERROR "Unexpected HC32F460 vendor startup call order")
endif()

# Count the reserved ranges as RAM without storing their contents in the ELF.
foreach(section IN ITEMS heap stack)
    string(REPLACE ".section    .${section}\n" ".section    .${section}, \"aw\", %nobits\n"
        startup_with_ram_section "${startup_fixed}")
    if(startup_with_ram_section STREQUAL startup_fixed)
        message(FATAL_ERROR "Unexpected HC32F460 vendor startup .${section} declaration")
    endif()
    set(startup_fixed "${startup_with_ram_section}")
endforeach()

set(startup_file "${CMAKE_CURRENT_BINARY_DIR}/startup_hc32f460.S")
file(GENERATE OUTPUT "${startup_file}" CONTENT "${startup_fixed}")

# Each source is gated by the generated board's hc32f4xx_conf.h. Build the
# driver sources with the firmware target so they see that board's settings.
file(GLOB ddl_sources "${ddl}/src/*.c")
# USB includes an application-specific middleware header even when disabled.
list(REMOVE_ITEM ddl_sources "${ddl}/src/hc32_ll_usb.c")
add_library(arch-hc32f460 INTERFACE)
set_property(TARGET arch-hc32f460 PROPERTY FLY_VENDOR_SOURCE_DIR "${hc32_source}")
target_compile_definitions(arch-hc32f460 INTERFACE HC32F460 USE_DDL_DRIVER)
target_include_directories(arch-hc32f460 SYSTEM INTERFACE
    "${cmsis}/Include"
    "${device}/Include"
    "${ddl}/inc"
)
target_sources(arch-hc32f460 INTERFACE
    "${startup_file}"
    "${device}/Source/system_hc32f460.c"
    "${CMAKE_CURRENT_SOURCE_DIR}/sbrk.c"
    ${ddl_sources}
)

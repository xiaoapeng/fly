function(_fly_mirror_firmware_exclusion executable)
    # Leave the property unset when the executable inherits its directory's setting.
    get_property(exclusion_set TARGET "${executable}" PROPERTY EXCLUDE_FROM_ALL SET)
    if(exclusion_set)
        get_property(images_target TARGET "${executable}" PROPERTY FLY_FIRMWARE_IMAGES_TARGET)
        set_property(TARGET "${images_target}" PROPERTY EXCLUDE_FROM_ALL
            "$<TARGET_GENEX_EVAL:${executable},$<TARGET_PROPERTY:${executable},EXCLUDE_FROM_ALL>>")
    endif()
endfunction()

function(fly_add_target_bin ELF_FILE)
    get_property(output_dir TARGET "${ELF_FILE}" PROPERTY RUNTIME_OUTPUT_DIRECTORY)
    if(NOT output_dir)
        set(output_dir "${CMAKE_CURRENT_BINARY_DIR}")
    endif()
    set(debug_file "${output_dir}/${ELF_FILE}.debug")
    set(link_outputs "${debug_file}")
    if("${ARGV1}" STREQUAL "APPLICATION" AND DEFINED FLY_PACK_SYMBOL_FINGERPRINT)
        # Make 3.81 compares whole seconds. Invalidate a private stamp by content
        # even when fly-packs.cmake and the previous ELF have identical mtimes.
        set(stamp "${CMAKE_CURRENT_BINARY_DIR}/CMakeFiles/${ELF_FILE}.symbols")
        set(identity "${CMAKE_BUILD_TYPE}-${FLY_PACK_SYMBOL_FINGERPRINT}")
        if(EXISTS "${stamp}")
            file(STRINGS "${stamp}" previous)
            if(NOT previous STREQUAL identity)
                file(REMOVE "${stamp}")
            endif()
        endif()
        list(APPEND link_outputs "${stamp}")
        # Write before objcopy updates the ELF so the stamp is never newer than it.
        add_custom_command(TARGET "${ELF_FILE}" POST_BUILD
            COMMAND "${CMAKE_COMMAND}" -E echo "${identity}" > "${stamp}" VERBATIM)
    endif()
    # Make ignores missing POST_BUILD byproducts. Empty recipes keep missing
    # prerequisites absent until a real link recreates the stamp and DWARF.
    if(CMAKE_GENERATOR MATCHES "Makefiles")
        foreach(output IN LISTS link_outputs)
            add_custom_command(OUTPUT "${output}" COMMAND "${CMAKE_COMMAND}" -E true COMMENT "" VERBATIM)
            target_sources("${ELF_FILE}" PRIVATE "${output}")
            set_property(TARGET "${ELF_FILE}" APPEND PROPERTY LINK_DEPENDS "${output}")
        endforeach()
        set(link_outputs "")
    endif()
    add_custom_command(
        TARGET ${ELF_FILE}
        POST_BUILD
        BYPRODUCTS
            "${output_dir}/${ELF_FILE}.list"
            "${output_dir}/${ELF_FILE}.S"
            ${link_outputs}
        COMMAND ${CMAKE_SIZE} --format=berkeley $<TARGET_FILE:${ELF_FILE}>
        COMMAND ${CMAKE_OBJDUMP} --all-headers --demangle --disassemble $<TARGET_FILE:${ELF_FILE}> > ${ELF_FILE}.list
        COMMAND ${CMAKE_OBJDUMP} -d -S -s $<TARGET_FILE:${ELF_FILE}> > ${ELF_FILE}.S
        COMMAND ${CMAKE_OBJCOPY} --only-keep-debug $<TARGET_FILE:${ELF_FILE}> ${ELF_FILE}.debug
        COMMAND ${CMAKE_OBJCOPY} --strip-debug $<TARGET_FILE:${ELF_FILE}> 
        COMMAND ${CMAKE_OBJCOPY} --add-gnu-debuglink=${ELF_FILE}.debug $<TARGET_FILE:${ELF_FILE}> 
        WORKING_DIRECTORY "${output_dir}"
        COMMENT "Preparing ${ELF_FILE} debug symbols and listings"
    )

    # BIN and HEX can be recreated from the linked ELF, even after it was stripped.
    set(binary "${output_dir}/${ELF_FILE}.bin")
    set(hex "${output_dir}/${ELF_FILE}.hex")
    if(CMAKE_GENERATOR MATCHES "Makefiles")
        # The old images can also have the same whole-second timestamp as the
        # new ELF. Discard them only after a successful link and extraction.
        add_custom_command(TARGET "${ELF_FILE}" POST_BUILD
            COMMAND "${CMAKE_COMMAND}" -E rm -f "${binary}" "${hex}" VERBATIM)
    endif()
    add_custom_command(
        OUTPUT "${binary}"
        COMMAND "${CMAKE_OBJCOPY}" --strip-debug --strip-unneeded -O binary "$<TARGET_FILE:${ELF_FILE}>" "${binary}"
        DEPENDS "${ELF_FILE}"
        VERBATIM
    )
    add_custom_command(
        OUTPUT "${hex}"
        COMMAND "${CMAKE_OBJCOPY}" --strip-debug --strip-unneeded -O ihex "$<TARGET_FILE:${ELF_FILE}>" "${hex}"
        DEPENDS "${ELF_FILE}"
        VERBATIM
    )
    set(images_target "${ELF_FILE}_images")
    add_custom_target("${images_target}" ALL DEPENDS "${binary}" "${hex}")
    set_property(TARGET "${ELF_FILE}" PROPERTY FLY_FIRMWARE_IMAGES_TARGET "${images_target}")
    set_property(TARGET "${ELF_FILE}" PROPERTY FLY_FIRMWARE_BIN_FILE "${binary}")
    set_property(TARGET "${ELF_FILE}" PROPERTY FLY_FIRMWARE_DEBUG_FILE "${debug_file}")
    cmake_language(EVAL CODE "
        cmake_language(DEFER DIRECTORY \"\${CMAKE_SOURCE_DIR}\"
            CALL _fly_mirror_firmware_exclusion [[${ELF_FILE}]])
    ")
    string(SHA256 binary_key "${binary}")
    set_property(GLOBAL PROPERTY "_FLY_FIRMWARE_IMAGES_FOR_${binary_key}" "${images_target}")
endfunction()

function(fly_add_target_map TARGET_NAME)
    # 确保是目标存在
    if(NOT TARGET ${TARGET_NAME})
        message(FATAL_ERROR "Target ${TARGET_NAME} does not exist")
    endif()

    # 设置 map 文件输出路径
    get_property(output_dir TARGET "${TARGET_NAME}" PROPERTY RUNTIME_OUTPUT_DIRECTORY)
    if(NOT output_dir)
        set(output_dir "${CMAKE_CURRENT_BINARY_DIR}")
    endif()
    set(MAP_FILE "${output_dir}/${TARGET_NAME}.map")

    if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
        # GNU ld on Linux: -Wl,-Map=file.map
        target_link_options(${TARGET_NAME} PRIVATE
            "-Wl,-Map=${MAP_FILE}"
        )
    elseif(CMAKE_SYSTEM_NAME STREQUAL "Generic")
        target_link_options(${TARGET_NAME} PRIVATE
            "-Wl,-Map=${MAP_FILE}"
        )
    elseif(CMAKE_SYSTEM_NAME STREQUAL "Darwin")
        # ld64 on macOS: -Wl,-map,file.map
        target_link_options(${TARGET_NAME} PRIVATE
            "-Wl,-map,${MAP_FILE}"
        )
    elseif(CMAKE_SYSTEM_NAME STREQUAL "Windows")
        # MSVC link.exe on Windows: /MAP:file.map
        if(MSVC)
            target_link_options(${TARGET_NAME} PRIVATE
                "/MAP:${MAP_FILE}"
            )
        else()
            # MinGW on Windows: -Wl,-Map=file.map
            target_link_options(${TARGET_NAME} PRIVATE
                "-Wl,-Map=${MAP_FILE}"
            )
        endif()
    elseif(CMAKE_SYSTEM_NAME STREQUAL "FreeBSD")
        # FreeBSD 使用 GNU ld
        target_link_options(${TARGET_NAME} PRIVATE
            "-Wl,-Map=${MAP_FILE}"
        )
    else()
        # 其他系统，尝试 GNU 语法，输出警告
        message(WARNING "Unsupported system ${CMAKE_SYSTEM_NAME} for map file generation, trying GNU style")
        target_link_options(${TARGET_NAME} PRIVATE
            "-Wl,-Map=${MAP_FILE}"
        )
    endif()

    # 添加清理规则，清理 map 文件
    set_property(DIRECTORY APPEND PROPERTY ADDITIONAL_CLEAN_FILES "${MAP_FILE}")
    
    # 输出信息
    message(STATUS "Map file will be generated: ${MAP_FILE}")
endfunction(fly_add_target_map)

function(fly_add_target_memory_report TARGET_NAME)
    target_link_options(${TARGET_NAME}  PRIVATE
        "-Wl,--print-memory-usage"
    )
endfunction(fly_add_target_memory_report)

function(_fly_find_gcc_toolchain CROSS_COMPILE_PREFIX)

    find_program(TMP_CMAKE_C_COMPILER    ${CROSS_COMPILE_PREFIX}gcc NO_CACHE)
    find_program(TMP_CMAKE_CXX_COMPILER  ${CROSS_COMPILE_PREFIX}g++ NO_CACHE)
    find_program(TMP_CMAKE_ASM_COMPILER  ${CROSS_COMPILE_PREFIX}gcc NO_CACHE)
    find_program(TMP_CMAKE_OBJCOPY       ${CROSS_COMPILE_PREFIX}objcopy NO_CACHE)
    find_program(TMP_CMAKE_OBJDUMP       ${CROSS_COMPILE_PREFIX}objdump NO_CACHE)
    find_program(TMP_CMAKE_SIZE          ${CROSS_COMPILE_PREFIX}size NO_CACHE)
    find_program(TMP_CMAKE_GDB           ${CROSS_COMPILE_PREFIX}gdb NO_CACHE)
    find_program(TMP_CMAKE_GDB           gdb-multiarch NO_CACHE)
    find_program(TMP_CMAKE_LINKER        ${CROSS_COMPILE_PREFIX}ld NO_CACHE)
    find_program(TMP_CMAKE_NM            ${CROSS_COMPILE_PREFIX}nm NO_CACHE)
    find_program(TMP_CMAKE_STRIP         ${CROSS_COMPILE_PREFIX}strip NO_CACHE)

    # GCC's archive tools load the matching LTO plugin when indexing objects.
    get_filename_component(compiler_dir "${TMP_CMAKE_C_COMPILER}" DIRECTORY)
    find_program(TMP_CMAKE_AR NAMES ${CROSS_COMPILE_PREFIX}gcc-ar
        PATHS "${compiler_dir}" NO_DEFAULT_PATH NO_CACHE)
    find_program(TMP_CMAKE_AR NAMES ${CROSS_COMPILE_PREFIX}ar NO_CACHE)
    find_program(TMP_CMAKE_RANLIB NAMES ${CROSS_COMPILE_PREFIX}gcc-ranlib
        PATHS "${compiler_dir}" NO_DEFAULT_PATH NO_CACHE)
    find_program(TMP_CMAKE_RANLIB NAMES ${CROSS_COMPILE_PREFIX}ranlib NO_CACHE)

    set(CMAKE_C_COMPILER "${TMP_CMAKE_C_COMPILER}" CACHE INTERNAL "C compiler")
    set(CMAKE_CXX_COMPILER "${TMP_CMAKE_CXX_COMPILER}" CACHE INTERNAL "CXX compiler")
    set(CMAKE_ASM_COMPILER "${TMP_CMAKE_ASM_COMPILER}" CACHE INTERNAL "ASM compiler")
    set(CMAKE_OBJCOPY "${TMP_CMAKE_OBJCOPY}" CACHE INTERNAL "OBJCOPY")
    set(CMAKE_OBJDUMP "${TMP_CMAKE_OBJDUMP}" CACHE INTERNAL "OBJDUMP")
    set(CMAKE_AR "${TMP_CMAKE_AR}" CACHE INTERNAL "AR")
    if(TMP_CMAKE_RANLIB)
        set(CMAKE_RANLIB "${TMP_CMAKE_RANLIB}" CACHE INTERNAL "Archive indexer")
    endif()
    set(CMAKE_SIZE "${TMP_CMAKE_SIZE}" CACHE INTERNAL "SIZE")
    set(CMAKE_GDB "${TMP_CMAKE_GDB}" CACHE INTERNAL "GDB")
    set(CMAKE_LINKER "${TMP_CMAKE_LINKER}" CACHE INTERNAL "LD")
    set(CMAKE_NM "${TMP_CMAKE_NM}" CACHE INTERNAL "NM")
    set(CMAKE_STRIP "${TMP_CMAKE_STRIP}" CACHE INTERNAL "STRIP")

    message(STATUS "Using CC : ${CMAKE_C_COMPILER}")
    message(STATUS "Using CXX: ${CMAKE_CXX_COMPILER}")
    message(STATUS "Using ASM: ${CMAKE_ASM_COMPILER}")
    message(STATUS "Using AR : ${CMAKE_AR}")
    message(STATUS "Using LD : ${CMAKE_LINKER}")
    message(STATUS "Using NM : ${CMAKE_NM}")
    message(STATUS "Using STRIP : ${CMAKE_STRIP}")
    message(STATUS "Using SIZE : ${CMAKE_SIZE}")
    message(STATUS "Using OBJCOPY : ${CMAKE_OBJCOPY}")
    message(STATUS "Using OBJDUMP : ${CMAKE_OBJDUMP}")
    message(STATUS "Using GDB : ${CMAKE_GDB}")
endfunction()

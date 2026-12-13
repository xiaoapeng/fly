include_guard(GLOBAL)

set(FLY_FIRMWARE_IMAGE_TARGETS "" CACHE INTERNAL "Firmware image targets")

function(_fly_connect_firmware_outputs)
    get_property(packages GLOBAL PROPERTY _FLY_FIRMWARE_PACKAGES)
    foreach(package IN LISTS packages)
        get_target_property(dependencies "${package}" _FLY_FIRMWARE_DEPENDENCIES)
        get_target_property(parts "${package}" _FLY_FIRMWARE_PARTS)
        get_target_property(firmware_targets "${package}" _FLY_FIRMWARE_TARGETS)
        get_target_property(build_dir "${package}" BINARY_DIR)
        set(image_targets "")
        foreach(firmware_target IN LISTS firmware_targets)
            if(NOT TARGET "${firmware_target}")
                message(FATAL_ERROR "${package}: firmware target ${firmware_target} does not exist")
            endif()
            get_property(images_target TARGET "${firmware_target}" PROPERTY FLY_FIRMWARE_IMAGES_TARGET)
            if(NOT images_target)
                message(FATAL_ERROR
                    "${package}: register ${firmware_target} with fly_add_target_bin() in its defining directory")
            endif()
            list(APPEND image_targets "${images_target}")
        endforeach()
        foreach(dependency IN LISTS dependencies)
            if(TARGET "${dependency}")
                get_property(images_target TARGET "${dependency}" PROPERTY FLY_FIRMWARE_IMAGES_TARGET)
                list(APPEND image_targets ${images_target})
            endif()
        endforeach()
        foreach(part IN LISTS parts)
            # Keep the fifth field intact, including a possible Windows drive letter.
            if("${part}" MATCHES "^[^:]*:[^:]*:[^:]*:[^:]*:(.+)$")
                set(binary "${CMAKE_MATCH_1}")
                cmake_path(ABSOLUTE_PATH binary BASE_DIRECTORY "${build_dir}" NORMALIZE)
                string(SHA256 binary_key "${binary}")
                get_property(images_target GLOBAL PROPERTY "_FLY_FIRMWARE_IMAGES_FOR_${binary_key}")
                list(APPEND image_targets ${images_target})
            endif()
        endforeach()
        if(image_targets)
            list(REMOVE_DUPLICATES image_targets)
            add_dependencies("${package}" ${image_targets})
        endif()
    endforeach()
endfunction()

# FIRMWARE_TARGETS uses NAME:VERSION:ADDRESS:CAPACITY:TARGET for project outputs.
# FIRMWARE_LIST accepts paths to BIN files, with optional explicit symbol inputs.
function(fly_add_firmware_image target)
    cmake_parse_arguments(PARSE_ARGV 1 image "" "IMAGE_NAME;BOARD_ID;CHIP;CORE_ID;BOARD_MANIFEST"
        "FIRMWARE_TARGETS;FIRMWARE_LIST;SYMBOLS;EXTERNAL_SYMBOLS;DEPENDS")

    if(image_UNPARSED_ARGUMENTS OR image_KEYWORDS_MISSING_VALUES OR NOT image_IMAGE_NAME
        OR NOT image_BOARD_ID OR NOT image_CHIP OR NOT image_CORE_ID
        OR (NOT image_FIRMWARE_TARGETS AND NOT image_FIRMWARE_LIST))
        message(FATAL_ERROR "${target}: incomplete firmware image declaration")
    endif()

    set(parts ${image_FIRMWARE_LIST})
    set(firmware_targets)
    set(target_symbol_args)
    foreach(part IN LISTS image_FIRMWARE_TARGETS)
        if(NOT part MATCHES "^(([^:]+):[^:]+:[^:]+:[^:]+:)([a-zA-Z0-9_.+:-]+)$")
            message(FATAL_ERROR "${target}: invalid FIRMWARE_TARGETS entry '${part}', expected NAME:VERSION:ADDRESS:CAPACITY:TARGET")
        endif()
        set(prefix "${CMAKE_MATCH_1}")
        set(partition "${CMAKE_MATCH_2}")
        set(firmware_target "${CMAKE_MATCH_3}")
        list(APPEND firmware_targets "${firmware_target}")
        list(APPEND parts "${prefix}$<TARGET_PROPERTY:${firmware_target},FLY_FIRMWARE_BIN_FILE>")
        list(APPEND target_symbol_args --symbols "${partition}" "$<TARGET_FILE:${firmware_target}>"
            "$<TARGET_PROPERTY:${firmware_target},FLY_FIRMWARE_DEBUG_FILE>")
    endforeach()

    set(args
        --project-root "${CMAKE_SOURCE_DIR}"
        --target "${target}" --build-type "$<CONFIG>"
        --board-id "${image_BOARD_ID}" --chip "${image_CHIP}" --core-id "${image_CORE_ID}"
        --firmware-name "${image_IMAGE_NAME}"
        --firmware-parts ${parts}
        ${target_symbol_args})
    set(dependencies ${image_DEPENDS})
    if(image_BOARD_MANIFEST)
        list(APPEND args --board-manifest "${image_BOARD_MANIFEST}")
    endif()
    if(image_FIRMWARE_TARGETS OR image_SYMBOLS OR image_EXTERNAL_SYMBOLS)
        if(NOT CMAKE_OBJCOPY)
            message(FATAL_ERROR "${target}: firmware symbol packaging requires a toolchain objcopy")
        endif()
        list(APPEND args --objcopy "${CMAKE_OBJCOPY}")
    endif()
    while(image_SYMBOLS)
        list(LENGTH image_SYMBOLS remaining)
        if(remaining LESS 2)
            message(FATAL_ERROR "${target}: SYMBOLS expects partition and executable target pairs")
        endif()
        list(POP_FRONT image_SYMBOLS partition executable)
        if(NOT TARGET "${executable}")
            message(FATAL_ERROR "${target}: symbol target ${executable} does not exist")
        endif()
        get_target_property(build_dir "${executable}" BINARY_DIR)
        list(APPEND args --symbols "${partition}" "$<TARGET_FILE:${executable}>" "${build_dir}/${executable}.debug")
        list(APPEND dependencies "${executable}")
    endwhile()
    while(image_EXTERNAL_SYMBOLS)
        list(LENGTH image_EXTERNAL_SYMBOLS remaining)
        if(remaining LESS 3)
            message(FATAL_ERROR "${target}: EXTERNAL_SYMBOLS expects partition, ELF and debug file triples")
        endif()
        list(POP_FRONT image_EXTERNAL_SYMBOLS partition elf debug_file)
        list(APPEND args --external-symbols "${partition}" "${elf}" "${debug_file}")
    endwhile()

    list(APPEND FLY_FIRMWARE_IMAGE_TARGETS "${target}")
    set(FLY_FIRMWARE_IMAGE_TARGETS "${FLY_FIRMWARE_IMAGE_TARGETS}" CACHE INTERNAL "Firmware image targets")
    set(package "${target}_make_img")
    add_custom_target("${package}"
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/../tool/python/firmware_payload.py" ${args}
        DEPENDS ${dependencies}
        WORKING_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}"
        COMMENT "Packaging ${target} firmware"
        VERBATIM)
    set_property(TARGET "${package}" PROPERTY _FLY_FIRMWARE_DEPENDENCIES "${dependencies}")
    set_property(TARGET "${package}" PROPERTY _FLY_FIRMWARE_PARTS "${image_FIRMWARE_LIST}")
    set_property(TARGET "${package}" PROPERTY _FLY_FIRMWARE_TARGETS "${firmware_targets}")
    # Output rules may be registered after this package, including in a later subdirectory.
    get_property(scheduled GLOBAL PROPERTY _FLY_FIRMWARE_PACKAGES SET)
    if(NOT scheduled)
        cmake_language(DEFER DIRECTORY "${CMAKE_SOURCE_DIR}" CALL _fly_connect_firmware_outputs)
    endif()
    set_property(GLOBAL APPEND PROPERTY _FLY_FIRMWARE_PACKAGES "${package}")
endfunction()

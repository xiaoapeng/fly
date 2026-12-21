include_guard(GLOBAL)

# Publish a transformed BIN while retaining the executable's original symbols.
function(fly_add_mcuboot_image name)
    cmake_parse_arguments(PARSE_ARGV 1 image "" "TARGET;VERSION;HEADER_SIZE;SLOT_SIZE;ALIGN;TRUSTED_PUBLIC_KEY;BOOT_TARGET;TRAILER_SIZE;LAYOUT;LAYOUT_PROFILE" "")
    if(TARGET "${image_TARGET}" AND NOT DEFINED image_VERSION)
        get_property(image_VERSION TARGET "${image_TARGET}" PROPERTY FLY_FIRMWARE_VERSION)
    endif()
    if(image_BOOT_TARGET)
        get_property(key TARGET "${image_BOOT_TARGET}" PROPERTY FLY_MCUBOOT_TRUSTED_PUBLIC_KEY)
        if(key)
            get_property(partition TARGET "${image_TARGET}" PROPERTY FLY_FIRMWARE_PARTITION)
            get_property(links TARGET "${image_TARGET}" PROPERTY LINK_LIBRARIES)
            if(NOT partition STREQUAL "APP" OR NOT "fly::mcuboot-app" IN_LIST links)
                message(FATAL_ERROR "${name}: bind ${image_TARGET} to APP and link fly::mcuboot-app")
            endif()
            # 工程内 BOOT 已绑定布局和公钥，禁止将第二套参数静默覆盖。
            foreach(field IN ITEMS TRUSTED_PUBLIC_KEY HEADER_SIZE SLOT_SIZE ALIGN TRAILER_SIZE)
                if(DEFINED image_${field})
                    message(FATAL_ERROR "${name}: ${field} is provided by BOOT target ${image_BOOT_TARGET}")
                endif()
                get_target_property(image_${field} "${image_BOOT_TARGET}" FLY_MCUBOOT_${field})
            endforeach()
            # 只缓存显式覆盖，避免旧默认值遮住 app/CMakeLists.txt 中的版本修改。
            set(FLY_RELEASE_VERSION_ENV FLY_APP_VERSION CACHE INTERNAL "Release version override")
            if(DEFINED ENV{FLY_APP_VERSION})
                set(FLY_APP_VERSION "$ENV{FLY_APP_VERSION}" CACHE STRING "Signed application version" FORCE)
            endif()
            if(DEFINED CACHE{FLY_APP_VERSION})
                set(image_VERSION "$CACHE{FLY_APP_VERSION}")
            endif()
        endif()
    endif()
    if(image_UNPARSED_ARGUMENTS OR image_KEYWORDS_MISSING_VALUES OR NOT image_TARGET
       OR NOT image_VERSION OR NOT image_HEADER_SIZE OR NOT image_SLOT_SIZE OR NOT image_ALIGN)
        message(FATAL_ERROR "${name}: MCUboot requires TARGET, VERSION, HEADER_SIZE, SLOT_SIZE and ALIGN")
    endif()
    get_target_property(images "${image_TARGET}" FLY_FIRMWARE_IMAGES_TARGET)
    get_target_property(input "${image_TARGET}" FLY_FIRMWARE_BIN_FILE)
    get_target_property(debug "${image_TARGET}" FLY_FIRMWARE_DEBUG_FILE)
    if(NOT images OR NOT input OR NOT debug)
        message(FATAL_ERROR "${name}: call fly_add_target_bin(${image_TARGET}) before signing")
    endif()

    set(output "${CMAKE_CURRENT_BINARY_DIR}/${name}.signed.bin")
    set(metadata "${CMAKE_CURRENT_BINARY_DIR}/${name}.mcuboot.json")
    # Resolve the signing key at build time. Neither the build rules nor the
    # cache should contain it. The signer reuses a verified, unchanged image.
    set(trust_args)
    if(DEFINED image_LAYOUT_PROFILE OR DEFINED image_LAYOUT OR image_TRUSTED_PUBLIC_KEY OR image_BOOT_TARGET OR image_TRAILER_SIZE)
        if(NOT image_TRUSTED_PUBLIC_KEY OR NOT image_BOOT_TARGET OR NOT image_TRAILER_SIZE)
            message(FATAL_ERROR "${name}: specify TRUSTED_PUBLIC_KEY, BOOT_TARGET and TRAILER_SIZE together")
        endif()
        get_target_property(boot_images "${image_BOOT_TARGET}" FLY_FIRMWARE_IMAGES_TARGET)
        get_target_property(boot_bin "${image_BOOT_TARGET}" FLY_FIRMWARE_BIN_FILE)
        get_property(boot_layout TARGET "${image_BOOT_TARGET}" PROPERTY FLY_MCUBOOT_LAYOUT)
        if(NOT DEFINED image_LAYOUT)
            set(image_LAYOUT "${boot_layout}")
        elseif(DEFINED boot_layout AND NOT image_LAYOUT STREQUAL boot_layout)
            message(FATAL_ERROR "${name}: LAYOUT conflicts with BOOT target FLY_MCUBOOT_LAYOUT")
        endif()
        string(LENGTH "${image_LAYOUT}" layout_length)
        if(layout_length GREATER 128 OR NOT "${image_LAYOUT}" MATCHES "^[A-Za-z0-9][A-Za-z0-9_.:+-]*$")
            message(FATAL_ERROR "${name}: specify a valid MCUboot LAYOUT")
        endif()
        list(APPEND images "${boot_images}")
        set(trust_args --layout "${image_LAYOUT}" --trusted-public-key "${image_TRUSTED_PUBLIC_KEY}"
            --boot-bin "${boot_bin}" --trailer-size "${image_TRAILER_SIZE}")
        get_property(boot_profile TARGET "${image_BOOT_TARGET}" PROPERTY FLY_MCUBOOT_LAYOUT_PROFILE)
        if(NOT DEFINED image_LAYOUT_PROFILE)
            set(image_LAYOUT_PROFILE "${boot_profile}")
        elseif(DEFINED boot_profile AND NOT image_LAYOUT_PROFILE STREQUAL boot_profile)
            message(FATAL_ERROR "${name}: LAYOUT_PROFILE conflicts with BOOT target FLY_MCUBOOT_LAYOUT_PROFILE")
        endif()
        if(image_LAYOUT_PROFILE)
            if(NOT IS_ABSOLUTE "${image_LAYOUT_PROFILE}" OR NOT EXISTS "${image_LAYOUT_PROFILE}")
                message(FATAL_ERROR "${name}: LAYOUT_PROFILE must be an absolute path to an existing file")
            endif()
            list(APPEND trust_args --layout-profile "${image_LAYOUT_PROFILE}")
        endif()
    endif()
    add_custom_target("${name}"
        COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/mcuboot_image.py"
            --input "${input}" --output "${output}" --metadata "${metadata}"
            --version "${image_VERSION}" --header-size "${image_HEADER_SIZE}"
            --slot-size "${image_SLOT_SIZE}" --align "${image_ALIGN}" ${trust_args}
        BYPRODUCTS "${output}" "${metadata}"
        VERBATIM)
    add_dependencies("${name}" ${images})
    set_target_properties("${name}" PROPERTIES
        FLY_FIRMWARE_BIN_FILE "${output}"
        FLY_FIRMWARE_IMAGES_TARGET "${name}"
        FLY_FIRMWARE_ELF_FILE "$<TARGET_FILE:${image_TARGET}>"
        FLY_FIRMWARE_DEBUG_FILE "${debug}"
        FLY_FIRMWARE_IMAGE_FORMAT "mcuboot"
        FLY_FIRMWARE_IMAGE_METADATA "${metadata}"
        FLY_FIRMWARE_VERSION "${image_VERSION}"
        FLY_FIRMWARE_CAPACITY "${image_SLOT_SIZE}")
    foreach(field IN ITEMS PARTITION ADDRESS)
        get_property(value TARGET "${image_TARGET}" PROPERTY FLY_FIRMWARE_${field})
        if(DEFINED value)
            set_property(TARGET "${name}" PROPERTY FLY_FIRMWARE_${field} "${value}")
        endif()
    endforeach()
endfunction()

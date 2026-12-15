include_guard(GLOBAL)

# Publish a transformed BIN while retaining the executable's original symbols.
function(fly_add_mcuboot_image name)
    cmake_parse_arguments(PARSE_ARGV 1 image "" "TARGET;VERSION;HEADER_SIZE;SLOT_SIZE;ALIGN" "")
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
    add_custom_target("${name}"
        COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/mcuboot_image.py"
            --input "${input}" --output "${output}" --metadata "${metadata}"
            --version "${image_VERSION}" --header-size "${image_HEADER_SIZE}"
            --slot-size "${image_SLOT_SIZE}" --align "${image_ALIGN}"
        BYPRODUCTS "${output}" "${metadata}"
        VERBATIM)
    add_dependencies("${name}" "${images}")
    set_target_properties("${name}" PROPERTIES
        FLY_FIRMWARE_BIN_FILE "${output}"
        FLY_FIRMWARE_IMAGES_TARGET "${name}"
        FLY_FIRMWARE_ELF_FILE "$<TARGET_FILE:${image_TARGET}>"
        FLY_FIRMWARE_DEBUG_FILE "${debug}"
        FLY_FIRMWARE_MCUBOOT_METADATA "${metadata}"
        FLY_FIRMWARE_VERSION "${image_VERSION}"
        FLY_FIRMWARE_CAPACITY "${image_SLOT_SIZE}")
endfunction()

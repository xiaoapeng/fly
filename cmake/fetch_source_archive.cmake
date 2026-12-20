include_guard(GLOBAL)

# Resolve an application-selected source to a directory without changing its layout.
function(fly_fetch_source_archive output source sha256)
    cmake_parse_arguments(PARSE_ARGV 3 archive "CACHED_ONLY" "" "")
    if(archive_UNPARSED_ARGUMENTS)
        message(FATAL_ERROR "Unknown source archive options: ${archive_UNPARSED_ARGUMENTS}")
    endif()
    set(download_options "")
    if(archive_CACHED_ONLY)
        list(APPEND download_options --cached-only)
    endif()
    set(archive_helper "${FLY_TOP_DIR}/tools/python/fetch_source_archive.py")
    execute_process(
        COMMAND "${Python3_EXECUTABLE}" -B "${archive_helper}"
            "--source=${source}" "--sha256=${sha256}" "--cache-dir=${FLY_TOP_DIR}/dl/archives"
            "--cmake=${CMAKE_COMMAND}" ${download_options}
        WORKING_DIRECTORY "${FLY_WORKSPACE_DIR}"
        ENCODING UTF-8
        OUTPUT_VARIABLE source_dir
        OUTPUT_STRIP_TRAILING_WHITESPACE
        COMMAND_ERROR_IS_FATAL ANY
    )

    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
        "${archive_helper}" "${FLY_TOP_DIR}/tools/python/file_lock.py")
    if(NOT source MATCHES "^[A-Za-z][A-Za-z0-9+.-]*://")
        file(REAL_PATH "${source}" local_source BASE_DIRECTORY "${FLY_WORKSPACE_DIR}" EXPAND_TILDE)
        if(EXISTS "${local_source}" AND NOT IS_DIRECTORY "${local_source}")
            set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${local_source}")
        endif()
    endif()
    set("${output}" "${source_dir}" PARENT_SCOPE)
endfunction()


include_guard(GLOBAL)

function(fly_register_package_library PACKAGE_NAME)
    list(APPEND FLY_ALL_PACKAGE_LIB_LIST ${PACKAGE_NAME})
    set(FLY_ALL_PACKAGE_LIB_LIST "${FLY_ALL_PACKAGE_LIB_LIST}" CACHE INTERNAL "All package lib")
endfunction()

function(fly_link_package_libraries TARGET_NAME)
    target_link_libraries(${TARGET_NAME} ${FLY_ALL_PACKAGE_LIB_LIST})
endfunction()

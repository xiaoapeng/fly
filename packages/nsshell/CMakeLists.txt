if(CONFIG_PACKAGE_NSSHELL)
    include("${FLY_TOP_DIR}/cmake/fetch_git_project.cmake")
    fly_fetch_git_project(nsshell
        GIT_REPOSITORY "${CONFIG_PACKAGE_NSSHELL_GIT_REPOSITORY}"
        GIT_TAG "${CONFIG_PACKAGE_NSSHELL_GIT_COMMIT}"
    )
    set(NSSHELL_WITH_NANOSIG ON)
    fly_add_git_project_subdirectory(nsshell)
    set(shell_libraries nsshell nsshell_nanosig fly::nanosig)

    if(CONFIG_PACKAGE_NSSHELL_RTT)
        add_library(nsshell-rtt OBJECT rtt.c)
        fly_apply_project_warnings(nsshell-rtt)
        target_include_directories(nsshell-rtt PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}/include")
        target_link_libraries(nsshell-rtt PUBLIC fly::rtt)
        list(APPEND shell_libraries nsshell-rtt)
    endif()
    fly_register_package_library(nsshell ${shell_libraries})
endif()

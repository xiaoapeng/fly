include_guard(GLOBAL)

# 每次配置都从当前创建的公开别名重新收集，移除的组件不会留在查询结果中。
set(FLY_COMPONENTS "" CACHE INTERNAL "Linkable FLY targets")
function(_fly_add_component_alias name target)
    add_library(fly::${name} ALIAS ${target})
    list(APPEND FLY_COMPONENTS "fly::${name}")
    set(FLY_COMPONENTS "${FLY_COMPONENTS}" CACHE INTERNAL "Linkable FLY targets")
endfunction()

add_library(fly_packages INTERFACE)
_fly_add_component_alias(packages fly_packages)

function(_fly_link_interface target)
    foreach(library IN LISTS ARGN)
        target_link_libraries(${target} INTERFACE ${library})
        if(TARGET "${library}")
            get_target_property(type ${library} TYPE)
            if(type STREQUAL "OBJECT_LIBRARY")
                # 间接链接 OBJECT 库只传递使用要求，需要显式转发对象文件。
                target_link_libraries(${target} INTERFACE "$<TARGET_OBJECTS:${library}>")
            endif()
        endif()
    endforeach()
endfunction()

# 注册一个公开组件 fly::<name>，未指定内部目标时默认使用同名库。
function(fly_register_package_library name)
    set(libraries ${ARGN})
    if(NOT libraries)
        set(libraries "${name}")
    endif()
    set(component "fly_package_${name}")
    add_library(${component} INTERFACE)
    _fly_add_component_alias(${name} ${component})
    _fly_link_interface(${component} ${libraries})
    target_link_libraries(fly_packages INTERFACE ${component})
endfunction()

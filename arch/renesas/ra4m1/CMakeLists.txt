add_library(arch-ra4m1ab OBJECT EXCLUDE_FROM_ALL startup_ra4m1.c)
fly_apply_project_warnings(arch-ra4m1ab)
target_compile_definitions(arch-ra4m1ab PUBLIC R7FA4M1AB)

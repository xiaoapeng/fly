add_library(arch-ra2e1a9 OBJECT EXCLUDE_FROM_ALL startup_ra2e1.c)
fly_apply_project_warnings(arch-ra2e1a9)
target_compile_definitions(arch-ra2e1a9 PUBLIC R7FA2E1A9)

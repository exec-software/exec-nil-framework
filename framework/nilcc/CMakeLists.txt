# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT

# Build the Ny driver with the compiler produced by this build. Clang is
# needed to compile user sources, never to assemble or inspect this SDK.
set(output_dir "${CMAKE_CURRENT_BINARY_DIR}/generated/$<CONFIG>")
file(GLOB_RECURSE library_sources CONFIGURE_DEPENDS
    "${PROJECT_SOURCE_DIR}/nilstd/src/*.ny"
    "${PROJECT_SOURCE_DIR}/nilstd/src/*.mat"
    "${PROJECT_SOURCE_DIR}/nilstd/src/*.matrix")
add_custom_command(
    OUTPUT "${output_dir}/nilcc_program.inc"
    BYPRODUCTS "${output_dir}/nilcc.nil"
    COMMAND "${CMAKE_COMMAND}" -E make_directory "${output_dir}"
    COMMAND nilcompiler --quiet --no-bundle --emit-binary-nil --no-stdlib
            -I "${PROJECT_SOURCE_DIR}/nilstd/src" -o "${output_dir}/nilcc.nil"
            "${CMAKE_CURRENT_SOURCE_DIR}/main.ny"
    COMMAND "${CMAKE_COMMAND}" "-DDIRECTORY=${output_dir}"
            -P "${CMAKE_CURRENT_SOURCE_DIR}/embed.cmake"
    DEPENDS nilcompiler main.ny embed.cmake ${library_sources}
    VERBATIM)
# Order the include before host compilation without making generators
# resolve a configuration-specific source path during configuration.
add_custom_target(nilcc_bytecode DEPENDS "${output_dir}/nilcc_program.inc")
add_executable(nilcc host.cpp)
add_dependencies(nilcc nilcc_bytecode)
nil_apply_version(nilcc)
target_include_directories(nilcc PRIVATE "${output_dir}" "${PROJECT_SOURCE_DIR}/common")
target_link_libraries(nilcc PRIVATE nilcompiler_core)
install(TARGETS nilcc RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}")

if(BUILD_TESTING AND CMAKE_SYSTEM_NAME STREQUAL "Linux" AND Python3_Interpreter_FOUND)
    find_program(NILCC_TEST_CLANG clang)
    if(NILCC_TEST_CLANG)
        execute_process(COMMAND "${NILCC_TEST_CLANG}" --version
            RESULT_VARIABLE status OUTPUT_VARIABLE version ERROR_QUIET TIMEOUT 5)
        if(status EQUAL 0 AND version MATCHES "clang version ([0-9]+)" AND CMAKE_MATCH_1 GREATER_EQUAL 18)
            add_test(NAME nilcc.contract
                COMMAND "${Python3_EXECUTABLE}" "${PROJECT_SOURCE_DIR}/tests/tools/nilcc_contract.py"
                        --driver $<TARGET_FILE:nilcc>)
            set_tests_properties(nilcc.contract PROPERTIES LABELS "tools;native" TIMEOUT 180)
        endif()
    endif()
endif()

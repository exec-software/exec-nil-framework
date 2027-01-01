# Build the host probe with this tree's frontend and runtime. The exported
# owner function uses the same Matrix source and has no runtime dependency.
get_target_property(hive_definitions nilcompiler_core INTERFACE_COMPILE_DEFINITIONS)
set(NIL_BUILD_HIVEPICK OFF CACHE INTERNAL "This build includes native Hivemind tools")
if(NOT CMAKE_CROSSCOMPILING AND CMAKE_SYSTEM_NAME STREQUAL "Linux"
   AND CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|amd64|AMD64)$"
   AND "NY_HAS_LLVM=1" IN_LIST hive_definitions)
    set(NIL_BUILD_HIVEPICK ON CACHE INTERNAL "This build includes native Hivemind tools")
    set(hive_native "${PROJECT_SOURCE_DIR}/hive/native")
    set(hive_build "${PROJECT_BINARY_DIR}/generated/hive")
    configure_file("${hive_native}/hivepick.matrix" "${hive_build}/hivepick.matrix" @ONLY)
    configure_file("${hive_native}/hivespan.matrix" "${hive_build}/hivespan.matrix" COPYONLY)
    file(GLOB_RECURSE hive_std CONFIGURE_DEPENDS
        "${PROJECT_SOURCE_DIR}/nilstd/src/*.ny"
        "${PROJECT_SOURCE_DIR}/nilstd/src/*.mat"
        "${PROJECT_SOURCE_DIR}/nilstd/src/*.matrix")
    set(hive_object "${hive_build}/$<CONFIG>/hivespan.o")
    set(hive_nil "${hive_build}/$<CONFIG>/hivespan.nil")
    # The unbundled program is shared by the VM and native build. Passing
    # through it omits developer-specific profile paths from the shipped ELF.
    set(hive_program "${hive_build}/$<CONFIG>/hivepick.nil")
    set(hive_host "${hive_build}/$<CONFIG>/hivepick.o")
    add_custom_command(
        OUTPUT "${hive_program}"
        COMMAND "${CMAKE_COMMAND}" -E make_directory "${hive_build}/$<CONFIG>"
        COMMAND nilcompiler --quiet --no-stdlib -I "${PROJECT_SOURCE_DIR}/nilstd/src"
                -I "${hive_build}" --no-bundle --emit-binary-nil
                -o "${hive_program}" "${hive_build}/hivepick.matrix"
        DEPENDS nilcompiler "${hive_build}/hivepick.matrix" "${hive_build}/hivespan.matrix"
                ${hive_std}
        VERBATIM)
    add_custom_command(
        OUTPUT "${hive_host}"
        COMMAND nilassembler -o "${hive_host}" "${hive_program}"
        DEPENDS nilassembler "${hive_program}"
        VERBATIM)
    add_custom_command(
        OUTPUT "${hive_object}"
        BYPRODUCTS "${hive_nil}"
        COMMAND "${CMAKE_COMMAND}" -E make_directory "${hive_build}/$<CONFIG>"
        COMMAND nilcompiler --quiet --unmanaged --no-stdlib --no-bundle
                -o "${hive_nil}" "${hive_build}/hivespan.matrix"
        COMMAND nilassembler --unmanaged --freestanding --no-red-zone --code-model large
                --target x86_64-unknown-none-elf --export hivespan__owner
                -o "${hive_object}" "${hive_nil}"
        DEPENDS nilcompiler nilassembler "${hive_build}/hivespan.matrix"
        VERBATIM)
    add_custom_target(hivespan ALL DEPENDS "${hive_object}")
    add_executable(hivepick "${hive_host}")
    set_target_properties(hivepick PROPERTIES LINKER_LANGUAGE CXX)
    # The native assembler emits absolute addresses on x86-64, matching
    # nilcompiler's own Linux native link contract.
    target_link_options(hivepick PRIVATE -no-pie)
    target_link_libraries(hivepick PRIVATE nilruntime)
    install(TARGETS hivepick RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}" COMPONENT Hivemind)

    # Install extra files only when assembling the standalone AI workload.
    install(FILES "${hive_program}" "${hive_object}" "${hive_native}/hivespan.h" "${hive_build}/hivespan.matrix"
                  "${hive_build}/hivepick.matrix" "${hive_native}/README.md"
                  "${PROJECT_BINARY_DIR}/generated/sdk/LICENSE"
            DESTINATION "." COMPONENT Hivemind EXCLUDE_FROM_ALL)
    install(PROGRAMS "$<TARGET_FILE:nilprofile>" "$<TARGET_FILE:nilinterpreter>" DESTINATION "." COMPONENT Hivemind EXCLUDE_FROM_ALL)
    if(TARGET nilagent)
        install(PROGRAMS "$<TARGET_FILE:nilagent>" DESTINATION "." COMPONENT Hivemind EXCLUDE_FROM_ALL)
    endif()

    if(BUILD_TESTING AND Python3_Interpreter_FOUND)
        add_test(NAME hive.native-pick
            COMMAND "${Python3_EXECUTABLE}" -IB "${PROJECT_SOURCE_DIR}/tests/hive/native_pick.py"
                    --tool $<TARGET_FILE:hivepick> --version "${NIL_VERSION}"
                    --zip "${PROJECT_BINARY_DIR}/hive.zip" --vm $<TARGET_FILE:nilinterpreter>
                    --program "${hive_program}")
        add_test(NAME hive.freestanding-pick
            COMMAND "${Python3_EXECUTABLE}" -IB "${PROJECT_SOURCE_DIR}/tests/hive/freestanding_pick.py"
                    --object "${hive_object}" --cc "${CMAKE_CXX_COMPILER}")
        set_tests_properties(hive.native-pick hive.freestanding-pick
            PROPERTIES LABELS "hive;native;sdk" TIMEOUT 120)
    endif()
endif()

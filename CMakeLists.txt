cmake_minimum_required(VERSION 3.20)

option(NIL_BUILD_EXPERIMENTAL_TOOLS
       "Build experimental schema-extractor and agent tools"
       ON)

# A non-recursive clone has empty component directories. Diagnose them
# together without fetching dependencies or requiring Git at configure time.
include(cmake/NilSourceUnits.cmake)
nil_check_source_units("${CMAKE_CURRENT_SOURCE_DIR}")

include(cmake/NilVersion.cmake)
project(NILFramework
    VERSION "${NIL_VERSION_NUMERIC}"
    DESCRIPTION "Shared compiler, runtime, and tools for Ny, Matrix and Hivemind"
    LANGUAGES C CXX
)

include(GNUInstallDirs)
include(CTest)

option(NIL_ENABLE_LLVM "Enable the optional LLVM native backend" ON)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")
set(CMAKE_LIBRARY_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/lib")
set(CMAKE_ARCHIVE_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/lib")

if(MSVC)
    # Without /utf-8, MSVC reads a source file in the regional "ANSI" code page
    # and re-encodes narrow literals into it, so a non-ASCII string literal in
    # a UTF-8 source compiles to different bytes than it does elsewhere. The
    # framework is UTF-8 end to end, so say so for both charsets.
    add_compile_options(/utf-8)
    # And make the narrow Win32/CRT entry points agree: see cmake/utf8.manifest.
    add_link_options(/MANIFEST:EMBED
        "/MANIFESTINPUT:${CMAKE_CURRENT_SOURCE_DIR}/cmake/utf8.manifest")
endif()

if(APPLE)
    # The macOS desktop provider and its fixture are Objective-C++.
    enable_language(OBJCXX)
endif()

# The native runtime ABI for targets with no operating system. Built for
# every host because the sources are portable; only its link test is ELF.
add_library(nilruntime_freestanding STATIC
    nilruntime-freestanding/freestanding_runtime.cpp)
target_compile_features(nilruntime_freestanding PRIVATE cxx_std_17)
# Deliberately not position-independent. Every consumer of this archive links
# at a fixed address with no dynamic linker, and under PIC the weak host
# failure hook has to be reached through a GOT -- which is a section a kernel
# or vessel profile rejects outright. The link test pins that the resulting
# program has no GOT at all.
set_target_properties(nilruntime_freestanding PROPERTIES
    CXX_EXTENSIONS OFF
    POSITION_INDEPENDENT_CODE OFF)
if(NOT MSVC)
    # No hosted assumptions, no unwinder, no type information: a kernel or
    # loader links this archive without providing any of them.
    # -fno-pic is explicit because POSITION_INDEPENDENT_CODE OFF only stops
    # CMake adding -fPIC; a host whose compiler defaults to PIE (Ubuntu's does)
    # would still emit GOT-indirect code without it.
    target_compile_options(nilruntime_freestanding PRIVATE
        -ffreestanding -fno-exceptions -fno-rtti -fno-pic -fno-pie)
    # General registers only. The runtime has no floating point of its own, but
    # at -O2 the compiler vectorizes its zero and copy loops into SSE, and a
    # kernel profile that denies inherited x87/SIMD state -- by leaving CR0.TS
    # set, which is the ordinary way to do it -- faults on the first such
    # instruction. A consumer cannot opt out of what is already in the archive,
    # so the archive gives up the registers it does not need.
    include(CheckCXXCompilerFlag)
    check_cxx_compiler_flag(-mgeneral-regs-only NIL_GENERAL_REGS_ONLY)
    if(NIL_GENERAL_REGS_ONLY)
        target_compile_options(nilruntime_freestanding PRIVATE -mgeneral-regs-only)
    endif()
endif()

# Shipped in the SDK beside the hosted runtime. A freestanding consumer has no
# other way to resolve the hooks an emitted object imports.
install(TARGETS nilruntime_freestanding ARCHIVE DESTINATION ".")

add_subdirectory(nilcompiler)
add_subdirectory(nilinterpreter)
add_subdirectory(nillsp)
add_subdirectory(nildebugger)
add_subdirectory(nilassembler)
add_subdirectory(nillinker)
add_subdirectory(nilbuild)
add_subdirectory(niltest)
add_subdirectory(aperture)

if(NIL_BUILD_EXPERIMENTAL_TOOLS)
    add_subdirectory(nilschema)
    add_subdirectory(nilagent)
endif()

install(
    DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src/"
    DESTINATION "nilstd"
    FILES_MATCHING PATTERN "*.[nN][yY]" PATTERN "*.[mM][aA][tT][rR][iI][xX]" PATTERN "*.[mM][aA][tT]"
)

include(cmake/NilSdkLicense.cmake)
nil_install_sdk_license()
# The sealed SDK packager also produces this archive when staging from an
# older build. No Python dependency is needed to compile or run HVB.
find_package(Python3 3.8 QUIET COMPONENTS Interpreter)
if(Python3_Interpreter_FOUND)
    set(HIVE_SDK_SOURCES hive/__init__.py hive/__main__.py hive/author.py
        hive/_aiff.py hive/_text.py hive/_y4m.py
        hive/_avi.py hive/_riff.py hive/_view_probe.py hive/views.py
        hive/archive.py hive/_raster.py hive/data.py hive/debug.py hive/profile.py hive/editor.py hive/graph.py hive/hvb.py hive/live.py hive/session.py
        hive/writer.py hive/frames.py hive/origins.py hive/regression.py hive/regress.py hive/visits.py hive/causes.py hive/arithmetic.py hive/returns.py
        hive/_rerun.py hive/ui.py hive/stream.py hive/journal.py hive/recover.py hive/README.md
        nilcompiler/src/hive_opcodes.def scripts/hive_sdk.py)
    add_custom_command(OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/hive.zip"
        COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_SOURCE_DIR}/scripts/hive_sdk.py"
                "${CMAKE_CURRENT_BINARY_DIR}/hive.zip"
        DEPENDS ${HIVE_SDK_SOURCES} VERBATIM)
    add_custom_target(hive_sdk ALL DEPENDS "${CMAKE_CURRENT_BINARY_DIR}/hive.zip")
    install(FILES "${CMAKE_CURRENT_BINARY_DIR}/hive.zip" DESTINATION "." COMPONENT Hivemind)
endif()
add_subdirectory(nilprofile)
add_subdirectory(framework/nilcc)


if(BUILD_TESTING)
    add_executable(nil_console_input_state_tests tests/console_input_state_tests.cpp)
    target_compile_features(nil_console_input_state_tests PRIVATE cxx_std_17)
    target_include_directories(nil_console_input_state_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_link_libraries(nil_console_input_state_tests PRIVATE nilcompiler_core)
    add_test(NAME nil.console-input-state COMMAND $<TARGET_FILE:nil_console_input_state_tests>)
    set_tests_properties(nil.console-input-state PROPERTIES LABELS "console;runtime;embedding" TIMEOUT 30)
    add_executable(nil_durable_file_io_tests
        tests/durable_file_io_tests.cpp
        nilcompiler/src/secure_file_io.cpp)
    target_compile_features(nil_durable_file_io_tests PRIVATE cxx_std_17)
    target_include_directories(nil_durable_file_io_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
        target_sources(nil_durable_file_io_tests PRIVATE
            nilcompiler/src/secure_workspace_mutation.cpp
            nilcompiler/src/secure_workspace_remove.cpp)
        target_compile_definitions(nil_durable_file_io_tests PRIVATE NIL_TEST_WRAP_FSYNC=1)
        target_link_options(nil_durable_file_io_tests PRIVATE "-Wl,--wrap=fsync")
    endif()
    if(WIN32)
        target_link_libraries(nil_durable_file_io_tests PRIVATE advapi32)
        add_executable(nil_windows_durable_file_io_tests
            tests/windows_durable_file_io_tests.cpp
            nilcompiler/src/secure_file_io.cpp)
        target_compile_features(nil_windows_durable_file_io_tests PRIVATE cxx_std_17)
        target_link_libraries(nil_windows_durable_file_io_tests PRIVATE advapi32)
        add_test(NAME nil.windows-private-files-locks COMMAND $<TARGET_FILE:nil_windows_durable_file_io_tests>)
        set_tests_properties(nil.windows-private-files-locks PROPERTIES LABELS "stdlib;io;security;windows;rc" TIMEOUT 90)
        add_executable(nil_windows_durable_publication_tests tests/windows_durable_publication_tests.cpp)
        target_compile_features(nil_windows_durable_publication_tests PRIVATE cxx_std_17)
        target_link_libraries(nil_windows_durable_publication_tests PRIVATE advapi32)
        add_test(NAME nil.windows-durable-publication COMMAND $<TARGET_FILE:nil_windows_durable_publication_tests>)
        set_tests_properties(nil.windows-durable-publication PROPERTIES LABELS "stdlib;io;security;windows;rc" TIMEOUT 90)
    endif()
    add_test(NAME nil.durable-file-io COMMAND $<TARGET_FILE:nil_durable_file_io_tests>)
    set_tests_properties(nil.durable-file-io PROPERTIES LABELS "stdlib;io;security;rc" TIMEOUT 30)
    add_executable(nil_durable_vm_lifecycle_tests tests/durable_vm_lifecycle_tests.cpp)
    target_compile_features(nil_durable_vm_lifecycle_tests PRIVATE cxx_std_17)
    target_include_directories(nil_durable_vm_lifecycle_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_link_libraries(nil_durable_vm_lifecycle_tests PRIVATE nilcompiler_core)
    add_test(NAME nil.durable-vm-lifecycle COMMAND $<TARGET_FILE:nil_durable_vm_lifecycle_tests>)
    set_tests_properties(nil.durable-vm-lifecycle PROPERTIES LABELS "stdlib;io;security;vm;rc" TIMEOUT 30)
    foreach(nil_hook_profile IN ITEMS default override)
        add_executable(nil_freestanding_hook_${nil_hook_profile} tests/freestanding_hook_contract.cpp)
        target_compile_features(nil_freestanding_hook_${nil_hook_profile} PRIVATE cxx_std_17)
        target_link_libraries(nil_freestanding_hook_${nil_hook_profile} PRIVATE nilruntime_freestanding)
        if(nil_hook_profile STREQUAL "override")
            target_compile_definitions(nil_freestanding_hook_${nil_hook_profile} PRIVATE NIL_TEST_HOST_OVERRIDE=1)
        endif()
        if(UNIX AND NOT APPLE)
            target_link_options(nil_freestanding_hook_${nil_hook_profile} PRIVATE -no-pie)
        endif()
        add_test(NAME nil.freestanding-hook-${nil_hook_profile} COMMAND $<TARGET_FILE:nil_freestanding_hook_${nil_hook_profile}>)
        set_tests_properties(nil.freestanding-hook-${nil_hook_profile} PROPERTIES LABELS "runtime;rc" TIMEOUT 15)
    endforeach()
    if(WIN32)
        add_executable(nil_atomic_file_replace_tests tests/atomic_file_replace_tests.cpp)
        target_compile_features(nil_atomic_file_replace_tests PRIVATE cxx_std_17)
        target_link_libraries(nil_atomic_file_replace_tests PRIVATE advapi32)
        add_test(NAME nil.atomic-file-replace COMMAND $<TARGET_FILE:nil_atomic_file_replace_tests>)
        set_tests_properties(nil.atomic-file-replace PROPERTIES LABELS "tools;windows;publication;rc" TIMEOUT 15)
        # Keep the public backend declarations usable after real Windows RPC
        # headers, even in an LLVM-OFF build that normally hides this interface.
        add_library(nil_native_windows_header_contract OBJECT tests/native_windows_header_contract.cpp)
        target_compile_features(nil_native_windows_header_contract PRIVATE cxx_std_17)
        target_compile_definitions(nil_native_windows_header_contract PRIVATE NY_HAS_LLVM=1)
        target_include_directories(nil_native_windows_header_contract PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
        add_dependencies(nilcompiler nil_native_windows_header_contract)
    endif()
    add_executable(nil_compiler_module_fingerprint_tests tests/compiler_module_fingerprint_tests.cpp)
    target_compile_features(nil_compiler_module_fingerprint_tests PRIVATE cxx_std_17)
    if(WIN32)
        target_link_libraries(nil_compiler_module_fingerprint_tests PRIVATE advapi32)
    endif()
    add_test(NAME nilbuild.compiler-module-fingerprints COMMAND $<TARGET_FILE:nil_compiler_module_fingerprint_tests>)
    set_tests_properties(nilbuild.compiler-module-fingerprints PROPERTIES LABELS "tools;project;rc" TIMEOUT 30)
    add_executable(nil_compiler_module_darwin_tests tests/compiler_module_darwin_tests.cpp)
    target_compile_features(nil_compiler_module_darwin_tests PRIVATE cxx_std_17)
    if(APPLE)
        target_sources(nil_compiler_module_darwin_tests PRIVATE nilcompiler/src/compiler_module_fingerprint_darwin.cpp)
        target_compile_options(nil_compiler_module_darwin_tests PRIVATE -fblocks)
    endif()
    add_test(NAME compiler.darwin-module-fingerprint COMMAND $<TARGET_FILE:nil_compiler_module_darwin_tests>)
    set_tests_properties(compiler.darwin-module-fingerprint PROPERTIES LABELS "tools;project;rc" TIMEOUT 60)
    if(WIN32)
        target_link_libraries(nil_compiler_module_darwin_tests PRIVATE advapi32)
    endif()
    add_executable(nil_darwin_toolchain_inputs_tests tests/darwin_toolchain_inputs_tests.cpp)
    target_compile_features(nil_darwin_toolchain_inputs_tests PRIVATE cxx_std_17)
    if(WIN32)
        target_link_libraries(nil_darwin_toolchain_inputs_tests PRIVATE advapi32)
    endif()
    add_test(NAME nil.darwin-toolchain-inputs COMMAND $<TARGET_FILE:nil_darwin_toolchain_inputs_tests>)
    set_tests_properties(nil.darwin-toolchain-inputs PROPERTIES LABELS "tools;project;rc" TIMEOUT 60)
    if(APPLE)
        add_executable(nil_darwin_native_inputs_tests tests/darwin_native_inputs_tests.cpp)
        target_compile_features(nil_darwin_native_inputs_tests PRIVATE cxx_std_17)
        add_dependencies(nil_darwin_native_inputs_tests nilruntime)
        add_test(NAME nil.darwin-native-inputs COMMAND $<TARGET_FILE:nil_darwin_native_inputs_tests>
            "${NIL_NATIVE_LINKER_DRIVER}" "$<TARGET_FILE:nilruntime>")
        set_tests_properties(nil.darwin-native-inputs PROPERTIES LABELS "tools;project;rc" TIMEOUT 180)
    endif()

    # Test-only launcher for isolated editor integration runs. Reuse the
    # toolchain's bounded process/Job cleanup; never ship it in the SDK.
    add_executable(nil_vscode_host_runner
        vscode/test/host-runner.cpp
        nillinker/process_runner.cpp)
    target_compile_features(nil_vscode_host_runner PRIVATE cxx_std_17)
    if(WIN32)
        target_link_libraries(nil_vscode_host_runner PRIVATE shell32 advapi32)
        # Native adapter for executable fake-compiler fixtures, not shipped.
        add_executable(nil_vscode_compiler_fixture vscode/test/compiler-fixture-runner.cpp)
        target_compile_features(nil_vscode_compiler_fixture PRIVATE cxx_std_17)
        add_executable(nil_windows_console_utf8_tests tests/windows_console_utf8_tests.cpp)
        target_compile_features(nil_windows_console_utf8_tests PRIVATE cxx_std_17)
        add_test(NAME nil.windows-console-utf8 COMMAND $<TARGET_FILE:nil_windows_console_utf8_tests>)
        set_tests_properties(nil.windows-console-utf8 PROPERTIES
            LABELS "tools;windows;rc" TIMEOUT 30)
    endif()

    # Synthetic checked provider peers exercise loading and ownership without
    # a browser engine or signed-in desktop. Never packaged into the SDK.
    add_library(nil_webview_fixture_good SHARED tests/webview_provider_fixture.cpp)
    add_library(nil_webview_fixture_bad SHARED tests/webview_provider_fixture.cpp)
    target_compile_definitions(nil_webview_fixture_bad PRIVATE NILWV_FIXTURE_BAD_ABI=1)
    add_library(nil_webview_fixture_browser SHARED tests/webview_provider_fixture.cpp)
    target_compile_definitions(nil_webview_fixture_browser PRIVATE NILWV_FIXTURE_BROWSER=1)
    foreach(fixture IN ITEMS nil_webview_fixture_good nil_webview_fixture_bad nil_webview_fixture_browser)
        target_compile_features(${fixture} PRIVATE cxx_std_17)
        # Only the C provider ABI is shared across independently loaded fixtures.
        set_target_properties(${fixture} PROPERTIES CXX_VISIBILITY_PRESET hidden VISIBILITY_INLINES_HIDDEN YES)
    endforeach()
    add_executable(nil_webview_runtime_tests tests/webview_runtime_tests.cpp)
    target_link_libraries(nil_webview_runtime_tests PRIVATE nilruntime nil_webview_fixture_good Threads::Threads)
    target_include_directories(nil_webview_runtime_tests PRIVATE nilcompiler/src)
    add_dependencies(nil_webview_runtime_tests nil_webview_fixture_bad nil_webview_fixture_browser)
    add_test(NAME nil.webview-runtime COMMAND $<TARGET_FILE:nil_webview_runtime_tests>
        $<TARGET_FILE:nil_webview_fixture_good> $<TARGET_FILE:nil_webview_fixture_bad>
        $<TARGET_FILE:nil_webview_fixture_browser>)
    set_tests_properties(nil.webview-runtime PROPERTIES TIMEOUT 20)
    if(CMAKE_SYSTEM_NAME STREQUAL "Linux" AND CMAKE_SKIP_RPATH)
        set_tests_properties(nil.webview-runtime PROPERTIES
            ENVIRONMENT "LD_LIBRARY_PATH=$<TARGET_FILE_DIR:nil_webview_fixture_good>")
    endif()

    add_executable(nil_rooted_file_snapshot_tests tests/rooted_file_snapshot_tests.cpp)
    target_link_libraries(nil_rooted_file_snapshot_tests PRIVATE nilruntime)
    target_include_directories(nil_rooted_file_snapshot_tests PRIVATE nilcompiler/src)
    add_test(NAME nil.rooted-file-snapshot COMMAND $<TARGET_FILE:nil_rooted_file_snapshot_tests>)
    set_tests_properties(nil.rooted-file-snapshot PROPERTIES LABELS "storage;runtime;rc" TIMEOUT 60)
    if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
        add_executable(nil_rooted_file_walk_tests tests/rooted_file_walk_tests.cpp)
        target_link_libraries(nil_rooted_file_walk_tests PRIVATE nilruntime)
        target_include_directories(nil_rooted_file_walk_tests PRIVATE nilcompiler/src)
        add_test(NAME io.rooted-file-walk COMMAND $<TARGET_FILE:nil_rooted_file_walk_tests>)
        set_tests_properties(io.rooted-file-walk PROPERTIES LABELS "storage;io;runtime" TIMEOUT 30)
        add_executable(nil_secure_workspace_remove_tests tests/secure_workspace_remove_tests.cpp)
        target_compile_features(nil_secure_workspace_remove_tests PRIVATE cxx_std_17)
        target_include_directories(nil_secure_workspace_remove_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
        target_link_libraries(nil_secure_workspace_remove_tests PRIVATE nilruntime)
        add_test(NAME io.secure-workspace-remove COMMAND $<TARGET_FILE:nil_secure_workspace_remove_tests>)
        set_tests_properties(io.secure-workspace-remove PROPERTIES LABELS "io;runtime" TIMEOUT 40)
        add_executable(nil_rooted_file_stage_tests tests/rooted_file_stage_tests.cpp)
        target_compile_features(nil_rooted_file_stage_tests PRIVATE cxx_std_17)
        target_include_directories(nil_rooted_file_stage_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
        target_link_libraries(nil_rooted_file_stage_tests PRIVATE nilruntime)
        target_link_options(nil_rooted_file_stage_tests PRIVATE "-Wl,--wrap=pwrite" "-Wl,--wrap=fsync"
            "-Wl,--wrap=openat" "-Wl,--wrap=mkdirat" "-Wl,--wrap=lseek" "-Wl,--wrap=unlinkat")
        add_test(NAME io.rooted-file-stage-runtime COMMAND $<TARGET_FILE:nil_rooted_file_stage_tests>)
        set_tests_properties(io.rooted-file-stage-runtime PROPERTIES LABELS "io;runtime" TIMEOUT 20)
        add_executable(nil_process_support_tests tests/process_support_tests.cpp)
        target_include_directories(nil_process_support_tests PRIVATE nilcompiler/src)
        target_link_libraries(nil_process_support_tests PRIVATE nilcompiler_core Threads::Threads)
        add_test(NAME process.runtime COMMAND $<TARGET_FILE:nil_process_support_tests>)
        set_tests_properties(process.runtime PROPERTIES LABELS "process;runtime" TIMEOUT 30 SKIP_RETURN_CODE 77)
    endif()


    add_executable(nil_utf8_file_paths_tests tests/utf8_file_paths_tests.cpp)
    target_link_libraries(nil_utf8_file_paths_tests PRIVATE nilruntime)
    target_include_directories(nil_utf8_file_paths_tests PRIVATE nilcompiler/src)
    add_test(NAME nil.utf8-file-paths COMMAND $<TARGET_FILE:nil_utf8_file_paths_tests>)
    set_tests_properties(nil.utf8-file-paths PROPERTIES LABELS "storage;runtime;rc" TIMEOUT 30)
    if(MSVC)
        target_compile_definitions(nil_utf8_file_paths_tests PRIVATE NIL_EXPECT_UTF8_ACP=1)
        add_executable(nil_utf8_file_paths_unmanifested_tests tests/utf8_file_paths_tests.cpp)
        target_link_libraries(nil_utf8_file_paths_unmanifested_tests PRIVATE nilruntime)
        target_include_directories(nil_utf8_file_paths_unmanifested_tests PRIVATE nilcompiler/src)
        # Deliberately replace the directory's UTF-8 manifest link options.
        # The runtime ABI must not depend on its embedding application's ACP.
        set_property(TARGET nil_utf8_file_paths_unmanifested_tests PROPERTY LINK_OPTIONS /MANIFEST:NO)
        add_test(NAME nil.utf8-file-paths-unmanifested COMMAND $<TARGET_FILE:nil_utf8_file_paths_unmanifested_tests>)
        set_tests_properties(nil.utf8-file-paths-unmanifested PROPERTIES LABELS "storage;runtime;windows;rc" TIMEOUT 30)
    endif()

    set(NY_SMOKE_OUTPUT "${CMAKE_CURRENT_BINARY_DIR}/tests/hello.nil")
    set(NY_BINARY_SMOKE_OUTPUT
        "${CMAKE_CURRENT_BINARY_DIR}/tests/hello-binary.nil")
    set(NY_FUNCTIONS_OUTPUT
        "${CMAKE_CURRENT_BINARY_DIR}/tests/function-keywords.nil")
    set(NY_BINARY_FUNCTIONS_OUTPUT
        "${CMAKE_CURRENT_BINARY_DIR}/tests/function-keywords-binary.nil")
    set(NY_ARGUMENT_COUNT_INPUT
        "${CMAKE_CURRENT_BINARY_DIR}/tests/argument-count.nil")
    file(MAKE_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/tests")
    configure_file(
        "${CMAKE_CURRENT_SOURCE_DIR}/tests/interpreter/argument-count.nil.in"
        "${NY_ARGUMENT_COUNT_INPUT}"
        COPYONLY
    )

    add_executable(ny_nil_loader_tests tests/nil_loader_tests.cpp)
    target_link_libraries(ny_nil_loader_tests PRIVATE nilcompiler_core)
    target_compile_features(ny_nil_loader_tests PRIVATE cxx_std_17)

    add_test(NAME nil.loader COMMAND $<TARGET_FILE:ny_nil_loader_tests>)

    add_executable(nilbuild_windows_toolchain_inputs_tests tests/windows_toolchain_inputs_tests.cpp)
    target_compile_features(nilbuild_windows_toolchain_inputs_tests PRIVATE cxx_std_17)
    if(WIN32)
        target_link_libraries(nilbuild_windows_toolchain_inputs_tests PRIVATE advapi32)
    endif()
    add_test(NAME nilbuild.windows-toolchain-inputs COMMAND $<TARGET_FILE:nilbuild_windows_toolchain_inputs_tests>)
    set_tests_properties(nilbuild.windows-toolchain-inputs PROPERTIES LABELS "tools;project;rc" TIMEOUT 60)

    add_executable(nil_private_directory_tests tests/private_directory_tests.cpp)
    target_compile_features(nil_private_directory_tests PRIVATE cxx_std_17)
    if(WIN32)
        target_link_libraries(nil_private_directory_tests PRIVATE advapi32)
    endif()
    add_test(NAME nil.private-directory-contract COMMAND $<TARGET_FILE:nil_private_directory_tests>)
    set_tests_properties(nil.private-directory-contract PROPERTIES LABELS "tools;storage;rc" TIMEOUT 60)

    add_executable(ny_array_identity_vm_tests tests/vm_array_identity_tests.cpp)
    target_link_libraries(ny_array_identity_vm_tests PRIVATE nilcompiler_core)
    target_compile_features(ny_array_identity_vm_tests PRIVATE cxx_std_17)
    add_test(NAME nil.array-identity COMMAND $<TARGET_FILE:ny_array_identity_vm_tests>)
    set_tests_properties(nil.array-identity PROPERTIES LABELS "nil;interpreter;rc" TIMEOUT 30)

    add_executable(ny_execution_metrics tests/tools/vm_execution_metrics.cpp)
    target_link_libraries(ny_execution_metrics PRIVATE nilcompiler_core)
    target_compile_features(ny_execution_metrics PRIVATE cxx_std_17)

    add_executable(ny_fault_vm_tests tests/fault_vm_tests.cpp)
    target_link_libraries(ny_fault_vm_tests PRIVATE nilcompiler_core)
    target_compile_features(ny_fault_vm_tests PRIVATE cxx_std_17)
    add_test(NAME nil.fault-contract COMMAND $<TARGET_FILE:ny_fault_vm_tests>)
    add_executable(nil_anything_vm_tests tests/anything_vm_tests.cpp)
    target_link_libraries(nil_anything_vm_tests PRIVATE nilcompiler_core)
    target_compile_features(nil_anything_vm_tests PRIVATE cxx_std_17)
    add_test(NAME nil.dynamic-values COMMAND $<TARGET_FILE:nil_anything_vm_tests>)

    add_executable(ny_class_vm_tests tests/class_vm_tests.cpp)
    target_link_libraries(ny_class_vm_tests PRIVATE nilcompiler_core)
    target_compile_features(ny_class_vm_tests PRIVATE cxx_std_17)
    add_test(NAME nil.class-contract COMMAND $<TARGET_FILE:ny_class_vm_tests>)

    add_executable(nil_binding_reference_contract_tests tests/binding_reference_contract_tests.cpp)
    target_link_libraries(nil_binding_reference_contract_tests PRIVATE nilcompiler_core)
    target_compile_features(nil_binding_reference_contract_tests PRIVATE cxx_std_17)
    add_test(NAME nil.binding-reference-contract COMMAND $<TARGET_FILE:nil_binding_reference_contract_tests>)
    set_tests_properties(nil.binding-reference-contract PROPERTIES LABELS "nil;references;rc" TIMEOUT 30)

    add_executable(ny_context_manifest_tests tests/context_manifest_tests.cpp)
    target_link_libraries(ny_context_manifest_tests PRIVATE nilcompiler_core)
    target_compile_features(ny_context_manifest_tests PRIVATE cxx_std_17)
    add_test(NAME context.manifest COMMAND $<TARGET_FILE:ny_context_manifest_tests>)
    set_tests_properties(context.manifest PROPERTIES LABELS "tools;rc" TIMEOUT 30)

    add_executable(nil_context_registration_tests tests/context_registration_tests.cpp)
    target_link_libraries(nil_context_registration_tests PRIVATE nilcompiler_core)
    target_compile_features(nil_context_registration_tests PRIVATE cxx_std_17)
    add_test(NAME context.registration COMMAND $<TARGET_FILE:nil_context_registration_tests>)
    set_tests_properties(context.registration PROPERTIES LABELS "tools;codegen" TIMEOUT 30)

    add_executable(ny_parallel_runtime_tests tests/parallel_runtime_tests.cpp)
    target_link_libraries(ny_parallel_runtime_tests PRIVATE nilcompiler_core)
    target_compile_features(ny_parallel_runtime_tests PRIVATE cxx_std_17)
    add_test(NAME concurrency.runtime COMMAND $<TARGET_FILE:ny_parallel_runtime_tests>)
    set_tests_properties(concurrency.runtime PROPERTIES LABELS "concurrency;rc" TIMEOUT 30)

    add_executable(ny_ownership_typecheck_tests tests/ownership_typecheck_tests.cpp)
    target_link_libraries(ny_ownership_typecheck_tests PRIVATE nilcompiler_core)
    target_compile_features(ny_ownership_typecheck_tests PRIVATE cxx_std_17)
    add_test(NAME ownership.typecheck COMMAND $<TARGET_FILE:ny_ownership_typecheck_tests>)
    set_tests_properties(ownership.typecheck PROPERTIES LABELS "typecheck;ownership;rc" TIMEOUT 60)

    add_executable(ny_owned_contract_tests tests/owned_contract_tests.cpp)
    target_link_libraries(ny_owned_contract_tests PRIVATE nilcompiler_core)
    target_compile_features(ny_owned_contract_tests PRIVATE cxx_std_17)
    add_test(NAME nil.owned-contract COMMAND $<TARGET_FILE:ny_owned_contract_tests>)
    set_tests_properties(nil.owned-contract PROPERTIES LABELS "nil;ownership;rc" TIMEOUT 30)

    find_package(Threads REQUIRED)
    add_executable(nil_net_support_tests tests/net_support_tests.cpp)
    target_compile_features(nil_net_support_tests PRIVATE cxx_std_17)
    target_include_directories(nil_net_support_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_link_libraries(nil_net_support_tests PRIVATE Threads::Threads)
    if(WIN32)
        target_link_libraries(nil_net_support_tests PRIVATE ws2_32)
    endif()
    add_test(NAME net.support-contract COMMAND $<TARGET_FILE:nil_net_support_tests>)
    set_tests_properties(net.support-contract PROPERTIES LABELS "net;runtime;rc" TIMEOUT 60)

    add_executable(nil_net_lifecycle_tests tests/net_lifecycle_tests.cpp)
    target_compile_features(nil_net_lifecycle_tests PRIVATE cxx_std_17)
    target_include_directories(nil_net_lifecycle_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_link_libraries(nil_net_lifecycle_tests PRIVATE nilcompiler_core)
    add_test(NAME net.lifecycle-contract COMMAND $<TARGET_FILE:nil_net_lifecycle_tests>)
    set_tests_properties(net.lifecycle-contract PROPERTIES LABELS "net;runtime;vm;rc" TIMEOUT 60)

    add_executable(nil_file_time_support_tests tests/file_time_support_tests.cpp)
    target_compile_features(nil_file_time_support_tests PRIVATE cxx_std_17)
    target_include_directories(nil_file_time_support_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    add_test(NAME nil.file-time-support COMMAND $<TARGET_FILE:nil_file_time_support_tests>)
    set_tests_properties(nil.file-time-support PROPERTIES LABELS "io;runtime;rc" TIMEOUT 30)

    add_executable(ny_database_runtime_tests tests/database_runtime_tests.cpp)
    target_link_libraries(ny_database_runtime_tests PRIVATE nilruntime)
    target_include_directories(ny_database_runtime_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_compile_features(ny_database_runtime_tests PRIVATE cxx_std_17)
    add_test(NAME nil.database-runtime COMMAND $<TARGET_FILE:ny_database_runtime_tests>)
    set_tests_properties(nil.database-runtime PROPERTIES LABELS "database;runtime" SKIP_RETURN_CODE 77 TIMEOUT 60)

    add_executable(nil_database_postgresql_tests tests/database_postgresql_tests.cpp)
    target_link_libraries(nil_database_postgresql_tests PRIVATE nilruntime)
    target_include_directories(nil_database_postgresql_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_compile_features(nil_database_postgresql_tests PRIVATE cxx_std_17)
    add_test(NAME nil.database-postgresql-client COMMAND $<TARGET_FILE:nil_database_postgresql_tests>)
    set_tests_properties(nil.database-postgresql-client PROPERTIES LABELS "database;runtime" SKIP_RETURN_CODE 77 TIMEOUT 30)
    if(APPLE AND NOT "$ENV{NIL_TEST_DARWIN_RUNTIME_LIBRARY_PATH}" STREQUAL "")
        # The optional provider path belongs to this executing runtime only.
        # Keep compiler/build processes free of test-only dyld selection inputs.
        set_tests_properties(nil.database-postgresql-client PROPERTIES
            ENVIRONMENT "DYLD_FALLBACK_LIBRARY_PATH=$ENV{NIL_TEST_DARWIN_RUNTIME_LIBRARY_PATH}")
    endif()

    add_executable(nilagent_ipc_tests tests/nilagent_ipc_tests.cpp)
    target_link_libraries(nilagent_ipc_tests PRIVATE Threads::Threads)
    target_compile_features(nilagent_ipc_tests PRIVATE cxx_std_17)
    add_test(NAME nilagent.ipc COMMAND $<TARGET_FILE:nilagent_ipc_tests>)
    set_tests_properties(nilagent.ipc PROPERTIES LABELS "tools;ipc" TIMEOUT 30)
    add_executable(nilagent_window_discovery_tests tests/nilagent_window_discovery_tests.cpp)
    target_compile_features(nilagent_window_discovery_tests PRIVATE cxx_std_17)
    if(WIN32)
        target_link_libraries(nilagent_window_discovery_tests PRIVATE user32)
    endif()
    add_test(NAME nilagent.window-discovery COMMAND $<TARGET_FILE:nilagent_window_discovery_tests>)
    set_tests_properties(nilagent.window-discovery PROPERTIES LABELS "tools;windows" TIMEOUT 30 SKIP_RETURN_CODE 77)

    add_executable(nil_ai_transport_tests tests/ai_transport_tests.cpp)
    target_link_libraries(nil_ai_transport_tests PRIVATE Threads::Threads)
    target_compile_features(nil_ai_transport_tests PRIVATE cxx_std_17)
    if(WIN32)
        target_link_libraries(nil_ai_transport_tests PRIVATE Advapi32)
    endif()
    add_test(NAME nil.ai-transport COMMAND $<TARGET_FILE:nil_ai_transport_tests>)
    set_tests_properties(nil.ai-transport PROPERTIES LABELS "tools;ipc" TIMEOUT 30)

    add_executable(nil_vm_control_checkpoint_tests tests/vm_control_checkpoint_tests.cpp)
    target_link_libraries(nil_vm_control_checkpoint_tests PRIVATE nilcompiler_core Threads::Threads)
    target_compile_features(nil_vm_control_checkpoint_tests PRIVATE cxx_std_17)
    add_test(NAME nil.vm-control-checkpoints COMMAND $<TARGET_FILE:nil_vm_control_checkpoint_tests>)
    set_tests_properties(nil.vm-control-checkpoints PROPERTIES LABELS "tools;ipc;vm" TIMEOUT 30)

    add_executable(nil_ai_control_tests tests/ai_control_tests.cpp)
    target_link_libraries(nil_ai_control_tests PRIVATE nilcompiler_core Threads::Threads)
    target_compile_features(nil_ai_control_tests PRIVATE cxx_std_17)
    add_test(NAME nil.ai-control COMMAND $<TARGET_FILE:nil_ai_control_tests>)
    set_tests_properties(nil.ai-control PROPERTIES LABELS "tools;ipc;vm" TIMEOUT 30)

    add_executable(nil_etp_codec_tests tests/etp_codec_tests.cpp)
    target_compile_features(nil_etp_codec_tests PRIVATE cxx_std_17)
    add_test(NAME nil.etp-codec COMMAND $<TARGET_FILE:nil_etp_codec_tests>)
    set_tests_properties(nil.etp-codec PROPERTIES LABELS "tools;ipc;etp" TIMEOUT 30)

    add_executable(nil_ui_layout_tests tests/ui_layout_tests.cpp)
    target_compile_features(nil_ui_layout_tests PRIVATE cxx_std_17)
    add_test(NAME nil.ui-layout COMMAND $<TARGET_FILE:nil_ui_layout_tests>)
    set_tests_properties(nil.ui-layout PROPERTIES LABELS "ui;layout;parity" TIMEOUT 30)
    if(UNIX)
        # Also built on Linux for portable executable-adapter controls.
        # This fixture has no install/export rule.
        add_executable(nil_ui_appkit_compile_driver tests/ui_appkit_compile_driver.cpp)
        target_compile_features(nil_ui_appkit_compile_driver PRIVATE cxx_std_17)
    endif()

    # The provider fixture follows the provider: tests/ui_runtime_tests.cpp
    # inspects loaded GTK modules and symbol origins, so it describes the GTK
    # provider and cannot speak for Win32.
    if(WIN32)
        add_executable(nil_ui_runtime_win32_tests tests/ui_runtime_win32_tests.cpp)
        target_link_libraries(nil_ui_runtime_win32_tests PRIVATE nilruntime Threads::Threads)
        target_include_directories(nil_ui_runtime_win32_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
        target_compile_features(nil_ui_runtime_win32_tests PRIVATE cxx_std_17)
        set(NIL_UI_PROVIDER_TEST nil_ui_runtime_win32_tests)
    elseif(APPLE)
        add_executable(nil_ui_runtime_appkit_tests tests/ui_runtime_appkit_tests.mm)
        target_link_libraries(nil_ui_runtime_appkit_tests PRIVATE nilruntime Threads::Threads)
        target_include_directories(nil_ui_runtime_appkit_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
        target_compile_features(nil_ui_runtime_appkit_tests PRIVATE cxx_std_17)
        set(NIL_UI_PROVIDER_TEST nil_ui_runtime_appkit_tests)
        # Test-only input into the owning process's AppKit responder chain.
        # No install/export rule: SDKs never carry or load this fixture.
        add_library(nil_ui_appkit_input_driver SHARED tests/ui_appkit_input_driver.mm)
        target_compile_features(nil_ui_appkit_input_driver PRIVATE cxx_std_17)
        target_compile_options(nil_ui_appkit_input_driver PRIVATE -fobjc-arc)
        target_link_libraries(nil_ui_appkit_input_driver PRIVATE "-framework Cocoa")
    else()
        add_executable(nil_ui_runtime_tests tests/ui_runtime_tests.cpp)
        target_link_libraries(nil_ui_runtime_tests PRIVATE nilruntime Threads::Threads)
        target_include_directories(nil_ui_runtime_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
        target_compile_features(nil_ui_runtime_tests PRIVATE cxx_std_17)
        if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
            add_dependencies(nil_ui_runtime_tests nil_webview_fixture_browser)
            target_compile_definitions(nil_ui_runtime_tests PRIVATE
                NIL_UI_MOUNT_FIXTURE="$<TARGET_FILE:nil_webview_fixture_browser>")
            target_link_libraries(nil_webview_fixture_browser PRIVATE ${CMAKE_DL_LIBS})
        endif()
        set(NIL_UI_PROVIDER_TEST nil_ui_runtime_tests)
        if(NOT APPLE)
            add_executable(nil_game_runtime_tests tests/game_runtime_tests.cpp)
            target_link_libraries(nil_game_runtime_tests PRIVATE nilruntime Threads::Threads)
            target_compile_features(nil_game_runtime_tests PRIVATE cxx_std_17)
            add_executable(nil_game_input_tests tests/game_input_tests.cpp)
            target_link_libraries(nil_game_input_tests PRIVATE nilruntime Threads::Threads)
            target_compile_features(nil_game_input_tests PRIVATE cxx_std_17)
            add_test(NAME nil.game-input COMMAND $<TARGET_FILE:nil_game_input_tests>)
            set_tests_properties(nil.game-input PROPERTIES LABELS "game;runtime" TIMEOUT 15)
        endif()
    endif()
    add_test(NAME nil.ui-runtime COMMAND $<TARGET_FILE:${NIL_UI_PROVIDER_TEST}>)
    set_tests_properties(nil.ui-runtime PROPERTIES LABELS "ui;runtime" TIMEOUT 30)
    add_executable(nil_ui_lifecycle_tests tests/ui_lifecycle_tests.cpp)
    target_link_libraries(nil_ui_lifecycle_tests PRIVATE nilcompiler_core nilruntime ${CMAKE_DL_LIBS})
    target_compile_features(nil_ui_lifecycle_tests PRIVATE cxx_std_17)
    if(APPLE)
        # Its registry observer asks AppKit for the application's windows, so
        # the fixture is Objective-C++ on Darwin. Cocoa arrives with nilruntime.
        set_source_files_properties(tests/ui_lifecycle_tests.cpp PROPERTIES
            COMPILE_OPTIONS "-x;objective-c++")
    endif()

    add_executable(ny_native_owned_tests tests/native_owned_tests.cpp)
    target_link_libraries(ny_native_owned_tests PRIVATE nilruntime Threads::Threads)
    target_include_directories(ny_native_owned_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_compile_features(ny_native_owned_tests PRIVATE cxx_std_17)
    add_test(NAME native.owned-runtime COMMAND $<TARGET_FILE:ny_native_owned_tests>)
    set_tests_properties(native.owned-runtime PROPERTIES LABELS "native;ownership;rc" TIMEOUT 30)

    add_executable(ny_parser_tests tests/parser_tests.cpp)
    target_link_libraries(ny_parser_tests PRIVATE nilcompiler_core)
    target_compile_features(ny_parser_tests PRIVATE cxx_std_17)

    add_test(NAME parser.inline-assembly COMMAND $<TARGET_FILE:ny_parser_tests>)

    add_executable(nil_matrix_submission_parser_tests tests/matrix_submission_parser_tests.cpp)
    target_link_libraries(nil_matrix_submission_parser_tests PRIVATE nilcompiler_core)
    target_compile_features(nil_matrix_submission_parser_tests PRIVATE cxx_std_17)
    add_test(NAME matrix.submission-parser COMMAND $<TARGET_FILE:nil_matrix_submission_parser_tests>)
    set_tests_properties(matrix.submission-parser PROPERTIES LABELS "matrix;shell;rc" TIMEOUT 30)

    add_executable(nil_submission_profile_tests tests/submission_profile_tests.cpp)
    target_link_libraries(nil_submission_profile_tests PRIVATE nilcompiler_core)
    target_compile_features(nil_submission_profile_tests PRIVATE cxx_std_17)
    add_test(NAME nil.submission-profile COMMAND $<TARGET_FILE:nil_submission_profile_tests>)
    set_tests_properties(nil.submission-profile PROPERTIES LABELS "shell;contracts;rc" TIMEOUT 30)

    add_executable(nil_submission_request_tests tests/submission_request_tests.cpp)
    target_link_libraries(nil_submission_request_tests PRIVATE nilcompiler_core)
    target_compile_features(nil_submission_request_tests PRIVATE cxx_std_17)
    add_test(NAME matrix.submission-request COMMAND $<TARGET_FILE:nil_submission_request_tests>)
    set_tests_properties(matrix.submission-request PROPERTIES LABELS "matrix;shell;rc" TIMEOUT 30)

    add_executable(nil_submission_vm_tests tests/submission_vm_tests.cpp)
    target_link_libraries(nil_submission_vm_tests PRIVATE nilcompiler_core)
    target_compile_features(nil_submission_vm_tests PRIVATE cxx_std_17)
    add_test(NAME nil.submission-vm COMMAND $<TARGET_FILE:nil_submission_vm_tests>)
    set_tests_properties(nil.submission-vm PROPERTIES LABELS "matrix;shell;rc" TIMEOUT 30)

    add_executable(nil_submission_session_compile_tests tests/submission_session_compile_tests.cpp)
    target_link_libraries(nil_submission_session_compile_tests PRIVATE nilcompiler_core)
    target_compile_features(nil_submission_session_compile_tests PRIVATE cxx_std_17)
    add_test(NAME matrix.session-compile COMMAND $<TARGET_FILE:nil_submission_session_compile_tests>)
    set_tests_properties(matrix.session-compile PROPERTIES LABELS "matrix;shell;rc" TIMEOUT 30)

    add_executable(nil_submission_session_tests tests/submission_session_tests.cpp)
    target_link_libraries(nil_submission_session_tests PRIVATE nilcompiler_core)
    target_compile_features(nil_submission_session_tests PRIVATE cxx_std_17)
    add_test(NAME matrix.session COMMAND $<TARGET_FILE:nil_submission_session_tests>)
    set_tests_properties(matrix.session PROPERTIES LABELS "matrix;shell;rc" TIMEOUT 30)

    add_executable(nil_pattern_engine_tests tests/pattern_engine_tests.cpp)
    target_link_libraries(nil_pattern_engine_tests PRIVATE nilruntime)
    target_include_directories(nil_pattern_engine_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_compile_features(nil_pattern_engine_tests PRIVATE cxx_std_17)
    add_test(NAME nil.pattern-engine COMMAND $<TARGET_FILE:nil_pattern_engine_tests>)

    add_executable(nil_nildata_engine_tests tests/nildata_engine_tests.cpp)
    target_link_libraries(nil_nildata_engine_tests PRIVATE nilruntime)
    target_include_directories(nil_nildata_engine_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_compile_features(nil_nildata_engine_tests PRIVATE cxx_std_17)
    if(NIL_ENABLE_LIBYAML)
        target_compile_definitions(nil_nildata_engine_tests PRIVATE NIL_ENABLE_LIBYAML=1)
    endif()
    add_test(NAME nil.nildata-engine COMMAND $<TARGET_FILE:nil_nildata_engine_tests>)
    set_tests_properties(nil.nildata-engine PROPERTIES LABELS "serialization;runtime;rc" TIMEOUT 60)

    add_executable(nil_pattern_syntax_tests tests/pattern_syntax_tests.cpp)
    target_link_libraries(nil_pattern_syntax_tests PRIVATE nilcompiler_core)
    target_compile_features(nil_pattern_syntax_tests PRIVATE cxx_std_17)
    add_test(NAME nil.pattern-syntax COMMAND $<TARGET_FILE:nil_pattern_syntax_tests>)

    add_executable(ny_inline_asm_contract_tests tests/inline_asm_contract_tests.cpp)
    target_include_directories(ny_inline_asm_contract_tests PRIVATE
        "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_compile_features(ny_inline_asm_contract_tests PRIVATE cxx_std_17)
    add_test(NAME inline-assembly.contract COMMAND $<TARGET_FILE:ny_inline_asm_contract_tests>)

    add_executable(nil_binary32_tests tests/binary32_tests.cpp)
    target_include_directories(nil_binary32_tests PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_compile_features(nil_binary32_tests PRIVATE cxx_std_17)
    add_test(NAME nil.binary32-conversion COMMAND $<TARGET_FILE:nil_binary32_tests>)

    add_executable(ny_windows_target_tests tests/windows_target_tests.cpp)
    target_compile_features(ny_windows_target_tests PRIVATE cxx_std_17)
    add_test(NAME ny.windows-target COMMAND $<TARGET_FILE:ny_windows_target_tests>)
    set_tests_properties(ny.windows-target PROPERTIES LABELS "tools;native;rc" TIMEOUT 30)

    add_executable(ny_native_runtime_tests tests/native_runtime_tests.cpp)
    target_link_libraries(ny_native_runtime_tests PRIVATE nilruntime)
    target_include_directories(
        ny_native_runtime_tests
        PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src"
    )
    target_compile_features(ny_native_runtime_tests PRIVATE cxx_std_17)

    add_test(NAME native.runtime-abi COMMAND $<TARGET_FILE:ny_native_runtime_tests>)
    foreach(nil_dynamic_linkage IN ITEMS static shared)
        add_executable(nil_native_dynamic_${nil_dynamic_linkage}_tests tests/native_dynamic_tests.cpp)
        if(nil_dynamic_linkage STREQUAL "shared")
            target_link_libraries(nil_native_dynamic_${nil_dynamic_linkage}_tests PRIVATE nilruntime_shared)
        else()
            target_link_libraries(nil_native_dynamic_${nil_dynamic_linkage}_tests PRIVATE nilruntime)
        endif()
        target_include_directories(nil_native_dynamic_${nil_dynamic_linkage}_tests PRIVATE
            "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
        target_compile_features(nil_native_dynamic_${nil_dynamic_linkage}_tests PRIVATE cxx_std_17)
        add_test(NAME native.dynamic-values-${nil_dynamic_linkage}
            COMMAND $<TARGET_FILE:nil_native_dynamic_${nil_dynamic_linkage}_tests>)
        set_tests_properties(native.dynamic-values-${nil_dynamic_linkage} PROPERTIES
            LABELS "native;dynamic;rc" TIMEOUT 30)
    endforeach()

    # Exercise the distributed shared library as well as the static AOT runtime.
    add_executable(nil_shared_runtime_tests tests/native_runtime_tests.cpp)
    target_link_libraries(nil_shared_runtime_tests PRIVATE nilruntime_shared)
    target_include_directories(nil_shared_runtime_tests PRIVATE
        "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_compile_features(nil_shared_runtime_tests PRIVATE cxx_std_17)
    add_test(NAME native.shared-runtime-abi COMMAND $<TARGET_FILE:nil_shared_runtime_tests>)

    add_executable(ny_native_managed_gc_tests tests/native_managed_gc_tests.cpp)
    target_link_libraries(ny_native_managed_gc_tests PRIVATE nilruntime)
    target_include_directories(ny_native_managed_gc_tests PRIVATE
        "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_compile_features(ny_native_managed_gc_tests PRIVATE cxx_std_17)
    add_test(NAME native.managed-gc COMMAND $<TARGET_FILE:ny_native_managed_gc_tests>)

    add_executable(ny_native_fault_tests tests/native_fault_tests.cpp)
    target_link_libraries(ny_native_fault_tests PRIVATE nilruntime)
    target_include_directories(ny_native_fault_tests PRIVATE
        "${CMAKE_CURRENT_SOURCE_DIR}/nilcompiler/src")
    target_compile_features(ny_native_fault_tests PRIVATE cxx_std_17)
    add_test(NAME native.fault-runtime COMMAND $<TARGET_FILE:ny_native_fault_tests>)

    add_test(
        NAME nilinterpreter.arguments
        COMMAND $<TARGET_FILE:nilinterpreter>
                --no-ai
                "${NY_ARGUMENT_COUNT_INPUT}"
                alpha
                --
                beta
    )
    set_tests_properties(
        nilinterpreter.arguments
        PROPERTIES PASS_REGULAR_EXPRESSION "^2"
    )

    add_test(
        NAME nilcompiler.smoke
        COMMAND $<TARGET_FILE:nilcompiler>
                --no-stdlib
                --no-bundle
                --quiet
                --output "${NY_SMOKE_OUTPUT}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/smoke/hello.ny"
    )
    set_tests_properties(nilcompiler.smoke PROPERTIES FIXTURES_SETUP ny_smoke)

    add_test(
        NAME nilinterpreter.smoke
        COMMAND $<TARGET_FILE:nilinterpreter> "${NY_SMOKE_OUTPUT}"
    )
    set_tests_properties(
        nilinterpreter.smoke
        PROPERTIES
            FIXTURES_REQUIRED ny_smoke
            PASS_REGULAR_EXPRESSION "Hello from Ny"
    )

    add_test(
        NAME nilcompiler.binary-smoke
        COMMAND $<TARGET_FILE:nilcompiler>
                --no-stdlib
                --no-bundle
                --emit-binary-nil
                --quiet
                --output "${NY_BINARY_SMOKE_OUTPUT}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/smoke/hello.ny"
    )
    set_tests_properties(
        nilcompiler.binary-smoke
        PROPERTIES FIXTURES_SETUP ny_binary_smoke
    )

    add_test(
        NAME nil.binary-magic
        COMMAND "${CMAKE_COMMAND}"
                -DINPUT_FILE=${NY_BINARY_SMOKE_OUTPUT}
                -P "${CMAKE_CURRENT_SOURCE_DIR}/cmake/VerifyNilMagic.cmake"
    )
    set_tests_properties(
        nil.binary-magic
        PROPERTIES FIXTURES_REQUIRED ny_binary_smoke
    )

    add_test(
        NAME nilinterpreter.binary-smoke
        COMMAND $<TARGET_FILE:nilinterpreter> "${NY_BINARY_SMOKE_OUTPUT}"
    )
    set_tests_properties(
        nilinterpreter.binary-smoke
        PROPERTIES
            FIXTURES_REQUIRED ny_binary_smoke
            PASS_REGULAR_EXPRESSION "Hello from Ny"
    )

    set(NY_LIBRARY_TEST_ROOT "${CMAKE_CURRENT_BINARY_DIR}/tests/nillib")
    set(NY_LIBRARY_TEST_ARTIFACT
        "${NY_LIBRARY_TEST_ROOT}/sample/library.nil")
    set(NY_LIBRARY_CONSUMER_OUTPUT
        "${CMAKE_CURRENT_BINARY_DIR}/tests/binary-library-consumer.nil")
    file(MAKE_DIRECTORY "${NY_LIBRARY_TEST_ROOT}/sample")

    add_test(
        NAME nilcompiler.binary-library
        COMMAND $<TARGET_FILE:nilcompiler>
                --no-stdlib
                --no-bundle
                --emit-binary-nil
                --emit-library
                --quiet
                --output "${NY_LIBRARY_TEST_ARTIFACT}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/binary-library-module.ny"
    )
    set_tests_properties(
        nilcompiler.binary-library
        PROPERTIES FIXTURES_SETUP ny_binary_library
    )

    add_test(
        NAME nilcompiler.binary-library-import
        COMMAND $<TARGET_FILE:nilcompiler>
                --no-stdlib
                --sdk-path "${NY_LIBRARY_TEST_ROOT}"
                --no-bundle
                --emit-binary-nil
                --quiet
                --output "${NY_LIBRARY_CONSUMER_OUTPUT}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/binary-library-consumer.ny"
    )
    set_tests_properties(
        nilcompiler.binary-library-import
        PROPERTIES
            FIXTURES_REQUIRED ny_binary_library
            FIXTURES_SETUP ny_binary_library_consumer
    )

    add_test(
        NAME nilinterpreter.binary-library-consumer
        COMMAND $<TARGET_FILE:nilinterpreter>
                --no-ai
                "${NY_LIBRARY_CONSUMER_OUTPUT}"
    )
    set_tests_properties(
        nilinterpreter.binary-library-consumer
        PROPERTIES
            FIXTURES_REQUIRED ny_binary_library_consumer
            PASS_REGULAR_EXPRESSION "^42"
    )

    # Keep module-owned aliases scoped and make split-module declarations
    # available independent of source/worklist order. The argument order is
    # intentional: nilcompiler consumes its worklist from the back, so the
    # consumer is checked before the struct declaration in the second pass.
    set(NY_MODULE_SCOPE_OUTPUT
        "${CMAKE_CURRENT_BINARY_DIR}/tests/module-scope.nil")
    add_test(
        NAME nilcompiler.module-scope
        COMMAND $<TARGET_FILE:nilcompiler>
                --no-stdlib
                --no-bundle
                --quiet
                --output "${NY_MODULE_SCOPE_OUTPUT}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/module-scope-model.ny"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/module-scope-consumer.ny"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/module-scope-foreign-enum.ny"
    )
    set_tests_properties(
        nilcompiler.module-scope
        PROPERTIES FIXTURES_SETUP ny_module_scope
    )

    add_test(
        NAME nilinterpreter.module-scope
        COMMAND $<TARGET_FILE:nilinterpreter>
                --no-ai
                "${NY_MODULE_SCOPE_OUTPUT}"
    )
    set_tests_properties(
        nilinterpreter.module-scope
        PROPERTIES
            FIXTURES_REQUIRED ny_module_scope
            PASS_REGULAR_EXPRESSION "^42"
    )

    add_test(
        NAME nilcompiler.function-boundaries
        COMMAND $<TARGET_FILE:nilcompiler>
                --no-stdlib
                --no-bundle
                --quiet
                --output "${NY_FUNCTIONS_OUTPUT}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/function-keywords.ny"
    )
    set_tests_properties(
        nilcompiler.function-boundaries
        PROPERTIES FIXTURES_SETUP ny_function_boundaries
    )

    add_test(
        NAME nilinterpreter.function-boundaries
        COMMAND $<TARGET_FILE:nilinterpreter> "${NY_FUNCTIONS_OUTPUT}"
    )
    set_tests_properties(
        nilinterpreter.function-boundaries
        PROPERTIES
            FIXTURES_REQUIRED ny_function_boundaries
            PASS_REGULAR_EXPRESSION "Both syntax tests should work!"
    )

    add_test(
        NAME nilcompiler.binary-function-boundaries
        COMMAND $<TARGET_FILE:nilcompiler>
                --no-stdlib
                --no-bundle
                --emit-binary-nil
                --quiet
                --output "${NY_BINARY_FUNCTIONS_OUTPUT}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/function-keywords.ny"
    )
    set_tests_properties(
        nilcompiler.binary-function-boundaries
        PROPERTIES FIXTURES_SETUP ny_binary_function_boundaries
    )

    add_test(
        NAME nilinterpreter.binary-function-boundaries
        COMMAND $<TARGET_FILE:nilinterpreter> "${NY_BINARY_FUNCTIONS_OUTPUT}"
    )
    set_tests_properties(
        nilinterpreter.binary-function-boundaries
        PROPERTIES
            FIXTURES_REQUIRED ny_binary_function_boundaries
            PASS_REGULAR_EXPRESSION "Both syntax tests should work!"
    )

    # The route matrix and production-application contracts are the bulk of
    # the executable language baseline. Do not silently configure a reduced
    # test suite when testing was explicitly enabled.
    find_package(Python3 3.8 REQUIRED COMPONENTS Interpreter)
    if(Python3_Interpreter_FOUND)
        add_test(NAME nil.durable-file-io-routes
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/durable_file_io_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --nilstd "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" --runtime $<TARGET_FILE:nilruntime>
                --llvm "${NIL_ENABLE_LLVM}" --output "${CMAKE_BINARY_DIR}/durable-io-evidence")
        set_tests_properties(nil.durable-file-io-routes PROPERTIES LABELS "storage;stl;routes;rc" TIMEOUT 300)
        # The terminal below nil.std.io's line-oriented console. Driven on a
        # real pseudo-terminal, because the whole of what was added is what a
        # pipe cannot show: a measured window, a key read before Return, and
        # echo actually off.
        if(CMAKE_SYSTEM_NAME STREQUAL "Linux" OR CMAKE_SYSTEM_NAME STREQUAL "Darwin")
            add_test(NAME nil.terminal-routes
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/terminal_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --nilstd "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src")
            set_tests_properties(nil.terminal-routes PROPERTIES LABELS "io;stl;routes;rc" TIMEOUT 300)
            add_test(NAME nil.http-client-routes
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/http_client_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --nilstd "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src")
            set_tests_properties(nil.http-client-routes PROPERTIES LABELS "net;stl;routes;rc" TIMEOUT 300)
        endif()
        if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
            get_target_property(nil_native_contract_definitions nilcompiler_core INTERFACE_COMPILE_DEFINITIONS)
            if(NIL_ENABLE_LIBYAML AND "NY_HAS_LLVM=1" IN_LIST nil_native_contract_definitions)
                add_test(NAME nil.native-yaml-link-contract
                    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_yaml_link_contract.py"
                            --compiler $<TARGET_FILE:nilcompiler>
                            --assembler $<TARGET_FILE:nilassembler>
                            --linker $<TARGET_FILE:nillinker>
                            --runtime $<TARGET_FILE:nilruntime>
                            --yaml-library "${NIL_LIBYAML_LIBRARY}"
                            --nilstd "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src")
                set_tests_properties(nil.native-yaml-link-contract PROPERTIES LABELS "native;routes;serialization" TIMEOUT 120)
            endif()
            add_test(NAME nil.darwin-heap-accounting
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/darwin_heap_accounting_contract.py"
                    --cc "${CMAKE_C_COMPILER}" --output-parent "${CMAKE_BINARY_DIR}/test-evidence")
            set_tests_properties(nil.darwin-heap-accounting PROPERTIES LABELS "runtime;native;rc" TIMEOUT 120)
        endif()
        add_test(NAME nilbuild.llvm-dia-configuration
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/llvm_dia_cmake_contract.py"
                --helper "${CMAKE_CURRENT_SOURCE_DIR}/cmake/NilLlvmDia.cmake"
                --cmake "${CMAKE_COMMAND}" --generator "${CMAKE_GENERATOR}")
        set_tests_properties(nilbuild.llvm-dia-configuration PROPERTIES LABELS "build;tools;windows;rc" TIMEOUT 90)
        if(WIN32)
            add_test(NAME nil.windows-sdk-preflight
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/windows_sdk_preflight.py")
            set_tests_properties(nil.windows-sdk-preflight PROPERTIES LABELS "tools;sdk;windows;rc" TIMEOUT 60)
        endif()
        add_test(NAME nil.byte-file-path-oracle
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/test_byte_file_unicode_paths_contract.py")
        set_tests_properties(nil.byte-file-path-oracle PROPERTIES LABELS "storage;tools;rc" TIMEOUT 30)
        add_test(NAME nil.byte-file-unicode-routes
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/byte_file_unicode_paths_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --assembler $<TARGET_FILE:nilassembler> --linker $<TARGET_FILE:nillinker>
                --runtime $<TARGET_FILE:nilruntime> --nilstd "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.byte-file-unicode-routes PROPERTIES LABELS "storage;stl;routes;rc" TIMEOUT 480)
        # The pure-Ny crypto suites, against the vectors in RFC 8439. These
        # existed and were verified by hand for a day before anything ran
        # them: CMakeLists referenced nilstd/tests nowhere. The AEAD carried a
        # bug that whole time -- its mac_data used the bit count where section
        # 2.8.1 wants the byte count -- which round-tripped perfectly and
        # disagreed with every other implementation, so only a published
        # vector could catch it.
        add_test(NAME nil.crypto-vectors
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/crypto_vectors_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --nilstd "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --tests "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/tests")
        set_tests_properties(nil.crypto-vectors PROPERTIES LABELS "security;stl;routes;vectors" TIMEOUT 300)

        # NILMarkup reads documents and must never run them (NIL-0037). This
        # checks both halves: the reading routes, and that a recorded result
        # which no longer matches its source is reported STALE rather than
        # shown as current. It also checks the guarantee structurally, by
        # refusing the module any import that could start a process -- a
        # behavioural test can only show nothing ran this time.
        add_test(NAME nil.nilmarkup-routes
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/nilmarkup_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --nilstd "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src")
        set_tests_properties(nil.nilmarkup-routes PROPERTIES LABELS "stl;routes;documents" TIMEOUT 300)
        add_test(NAME nil.ordinary-io-oracle
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/test_ordinary_io_parity_contract.py")
        set_tests_properties(nil.ordinary-io-oracle PROPERTIES LABELS "storage;tools;stl" TIMEOUT 45)
        add_test(NAME nil.ordinary-io-interpreter
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/ordinary_io_parity_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --nilstd "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src")
        set_tests_properties(nil.ordinary-io-interpreter PROPERTIES LABELS "storage;stl;routes" TIMEOUT 330)

        add_test(NAME nil.ordinary-io-native
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/ordinary_io_native_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --assembler $<TARGET_FILE:nilassembler> --linker $<TARGET_FILE:nillinker>
                --runtime $<TARGET_FILE:nilruntime> --nilstd "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.ordinary-io-native PROPERTIES LABELS "storage;io;unicode;parity" TIMEOUT 660)
        add_test(NAME nil.ordinary-io-native-controls
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/test_ordinary_io_native_contract.py")
        set_tests_properties(nil.ordinary-io-native-controls PROPERTIES LABELS "storage;io" TIMEOUT 30)
        add_test(NAME nilinterpreter.ai-checkpoint-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/interpreter/ai_checkpoint_contract.py"
                --interpreter $<TARGET_FILE:nilinterpreter>)
        set_tests_properties(nilinterpreter.ai-checkpoint-contract PROPERTIES LABELS "tools;ipc;vm" TIMEOUT 60)
        if(UNIX)
            add_test(NAME nilinterpreter.ai-checkpoint-channel
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/interpreter/test_ai_checkpoint_channel.py")
            set_tests_properties(nilinterpreter.ai-checkpoint-channel PROPERTIES LABELS "tools;ipc" TIMEOUT 15)
        endif()
        add_test(NAME nildebugger.consumer-harness
            COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/validation/ny-3d/scripts/test_debugger_consumer.py")
        set_tests_properties(nildebugger.consumer-harness PROPERTIES
            LABELS "debugger;tools" TIMEOUT 90)
        add_test(NAME nil.process-contract-support
            COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/test_process_contract_support.py")
        set_tests_properties(nil.process-contract-support PROPERTIES LABELS "tools;process" TIMEOUT 30)
        find_program(NIL_UI_XVFB NAMES Xvfb DOC "Optional Xvfb for isolated desktop UI tests")
        add_test(NAME nil.etp-golden-frames
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/etp_golden_frames.py"
                --codec $<TARGET_FILE:nil_etp_codec_tests>)
        set_tests_properties(nil.etp-golden-frames PROPERTIES LABELS "tools;ipc;etp" TIMEOUT 30)
        add_test(NAME nil.ui-windows-display-harness
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/test_windows_ui_display_contract.py")
        set_tests_properties(nil.ui-windows-display-harness PROPERTIES LABELS "ui;tools;windows" TIMEOUT 45)
        set(NIL_UI_APPKIT_COMPILE_TEST_ARGS)
        if(TARGET nil_ui_appkit_compile_driver)
            set(NIL_UI_APPKIT_COMPILE_TEST_ARGS --compile-driver $<TARGET_FILE:nil_ui_appkit_compile_driver>)
            if(TARGET nil_ui_appkit_input_driver)
                list(APPEND NIL_UI_APPKIT_COMPILE_TEST_ARGS --input-driver $<TARGET_FILE:nil_ui_appkit_input_driver>)
            endif()
        endif()
        add_test(NAME nil.ui-appkit-display-harness
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/test_ui_appkit_display_contract.py"
                ${NIL_UI_APPKIT_COMPILE_TEST_ARGS})
        set_tests_properties(nil.ui-appkit-display-harness PROPERTIES LABELS "ui;tools;apple" TIMEOUT 30)
        set(NIL_UI_DISPLAY_CONTRACT "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/ui_display_contract.py")
        set(NIL_UI_DISPLAY_TIMEOUT 240)
        set(NIL_UI_DISPLAY_APPKIT_ARGS)
        if(APPLE)
            set(NIL_UI_DISPLAY_TIMEOUT 420)
            set(NIL_UI_DISPLAY_APPKIT_ARGS --appkit-input-driver $<TARGET_FILE:nil_ui_appkit_input_driver>
                --appkit-compile-driver $<TARGET_FILE:nil_ui_appkit_compile_driver>
                --appkit-evidence-directory "${CMAKE_CURRENT_BINARY_DIR}/appkit-input-evidence")
        endif()
        set(NIL_UI_DISPLAY_CONTROLS_ARGS)
        if(NOT APPLE) # The AppKit provider does not have these controls yet.
            set(NIL_UI_DISPLAY_CONTROLS_ARGS
                --controls-source "${CMAKE_CURRENT_SOURCE_DIR}/tests/ui/desktop_controls.matrix")
        endif()
        if(WIN32)
            set(NIL_UI_DISPLAY_CONTRACT "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/windows_ui_display_contract.py")
            set(NIL_UI_DISPLAY_TIMEOUT 660)
        endif()
        add_test(NAME nil.ui-display
            COMMAND "${Python3_EXECUTABLE}" "${NIL_UI_DISPLAY_CONTRACT}"
                --xvfb "${NIL_UI_XVFB}"
                --tester $<TARGET_FILE:niltest> --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>
                --sdk "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/ui/gtk_desktop.matrix"
                --interaction-source "${CMAKE_CURRENT_SOURCE_DIR}/tests/ui/gtk_interaction.matrix"
                --provider-test $<TARGET_FILE:${NIL_UI_PROVIDER_TEST}>
                --lifecycle-test $<TARGET_FILE:nil_ui_lifecycle_tests>
                --llvm "${NIL_ENABLE_LLVM}" ${NIL_UI_DISPLAY_CONTROLS_ARGS} ${NIL_UI_DISPLAY_APPKIT_ARGS})
        set_tests_properties(nil.ui-display PROPERTIES LABELS "ui;routes" SKIP_RETURN_CODE 77 TIMEOUT "${NIL_UI_DISPLAY_TIMEOUT}")
        if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
            add_test(NAME nil.ui-free-area
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/ui_free_area_contract.py"
                    --xvfb "${NIL_UI_XVFB}" --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --sdk "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/ui/gtk_free_area.ny"
                    --llvm "${NIL_ENABLE_LLVM}")
            set_tests_properties(nil.ui-free-area PROPERTIES LABELS "ui;routes" SKIP_RETURN_CODE 77 TIMEOUT 180)
        endif()
        if(TARGET nil_game_runtime_tests)
            add_test(NAME nil.game-display
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/game_display_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" --core $<TARGET_FILE:nil_game_runtime_tests>
                    --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/game/contract.matrix"
                    --ny-source "${CMAKE_CURRENT_SOURCE_DIR}/tests/game/small.ny" --llvm "${NIL_ENABLE_LLVM}")
            set_tests_properties(nil.game-display PROPERTIES LABELS "game;routes" SKIP_RETURN_CODE 77 TIMEOUT 180)
            add_test(NAME nil.game-wait-frame
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/game_wait_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/game/wait_frame.matrix" --llvm "${NIL_ENABLE_LLVM}")
            set_tests_properties(nil.game-wait-frame PROPERTIES LABELS "game;routes" SKIP_RETURN_CODE 77 TIMEOUT 180)
            add_test(NAME nil.game-responsive
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/game_wait_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" --responsive
                    --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/game/responsive.matrix" --llvm "${NIL_ENABLE_LLVM}")
            set_tests_properties(nil.game-responsive PROPERTIES LABELS "game;routes" SKIP_RETURN_CODE 77 TIMEOUT 180)
        endif()
        if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
            add_library(nil_display_fixture SHARED tests/display_provider_fixture.cpp)
            add_library(nil_display_layers SHARED tests/display_provider_fixture.cpp)
            target_compile_definitions(nil_display_layers PRIVATE NIL_DISPLAY_LAYERS=1)
            add_library(nil_display_save_only SHARED tests/display_provider_fixture.cpp)
            target_compile_definitions(nil_display_save_only PRIVATE NIL_DISPLAY_SAVE_ONLY=1)
            add_library(nil_display_bad_abi SHARED tests/display_provider_fixture.cpp)
            target_compile_definitions(nil_display_bad_abi PRIVATE NIL_DISPLAY_BAD_ABI=1)
            add_test(NAME nil.display-intrinsic-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/display_intrinsic_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                    --provider $<TARGET_FILE:nil_display_fixture> --incompatible $<TARGET_FILE:nil_display_bad_abi>
                    --layers $<TARGET_FILE:nil_display_layers> --partial $<TARGET_FILE:nil_display_save_only>
                    --llvm "${NIL_ENABLE_LLVM}")
            set_tests_properties(nil.display-intrinsic-contract PROPERTIES LABELS "display;routes;typecheck" TIMEOUT 180)
        endif()
        add_test(NAME nil.webview-intrinsic-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/webview_intrinsic_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --provider $<TARGET_FILE:nil_webview_fixture_browser>
                --assembler $<TARGET_FILE:nilassembler> --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.webview-intrinsic-contract PROPERTIES LABELS "webview;routes" TIMEOUT 180)
        add_test(NAME nil.ui-intrinsic-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/ui_intrinsic_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.ui-intrinsic-contract PROPERTIES LABELS "ui;routes;typecheck" TIMEOUT 180)
        add_test(NAME nil.pattern-loop-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/pattern_loop_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.pattern-loop-contract PROPERTIES LABELS "matrix;ny;routes;typecheck" TIMEOUT 180)
        add_test(NAME nil.checked-arithmetic-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/checked_arithmetic_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.checked-arithmetic-contract PROPERTIES LABELS "matrix;ny;routes;stdlib" TIMEOUT 180)
        get_target_property(NIL_HAS_PROOFS nilcompiler_core NIL_HAS_PROOFS)
        set(NIL_PROOF_TEST_ARGS)
        if(NOT NIL_HAS_PROOFS)
            list(APPEND NIL_PROOF_TEST_ARGS --unavailable)
        elseif(NIL_ENABLE_LLVM)
            list(APPEND NIL_PROOF_TEST_ARGS --native)
        endif()
        add_test(NAME nil.feature-options
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/feature_options.py"
                --compiler $<TARGET_FILE:nilcompiler> ${NIL_PROOF_TEST_ARGS})
        set_tests_properties(nil.feature-options PROPERTIES LABELS "matrix;ny;tools;typecheck" TIMEOUT 120)
        add_test(NAME nil.proof-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/proof_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                ${NIL_PROOF_TEST_ARGS})
        set_tests_properties(nil.proof-contract PROPERTIES LABELS "matrix;ny;routes;typecheck" TIMEOUT 180)
        set(NIL_PROOF_RECORD_ARGS)
        if(NIL_HAS_PROOFS)
            find_program(NIL_CVC5_EXECUTABLE NAMES cvc5 DOC "Independent SMT solver for proof record tests")
            if(NIL_CVC5_EXECUTABLE)
                list(APPEND NIL_PROOF_RECORD_ARGS --solver "${NIL_CVC5_EXECUTABLE}")
            endif()
        else()
            list(APPEND NIL_PROOF_RECORD_ARGS --unavailable)
        endif()
        add_test(NAME nil.proof-record-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/proof_record_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> ${NIL_PROOF_RECORD_ARGS})
        set_tests_properties(nil.proof-record-contract PROPERTIES LABELS "matrix;ny;tools;typecheck" TIMEOUT 180)
        add_test(NAME nil.caller-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/caller_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                ${NIL_PROOF_TEST_ARGS})
        set_tests_properties(nil.caller-contract PROPERTIES LABELS "matrix;ny;routes;typecheck" TIMEOUT 180)
        add_test(NAME nil.scan-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/scan_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                ${NIL_PROOF_TEST_ARGS})
        set_tests_properties(nil.scan-contract PROPERTIES LABELS "matrix;ny;routes;typecheck" TIMEOUT 180)
        add_test(NAME nil.checked-conversion-intrinsic-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/checked_conversion_intrinsic_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --assembler $<TARGET_FILE:nilassembler> --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.checked-conversion-intrinsic-contract PROPERTIES LABELS "routes;typecheck" TIMEOUT 180)
        add_test(NAME matrix.consider-block-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/consider_block_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --tester $<TARGET_FILE:niltest> --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(matrix.consider-block-contract PROPERTIES LABELS "matrix;routes" TIMEOUT 120)
        set(NIL_UI_TEST_ROUTES vm)
        if(NIL_ENABLE_LLVM)
            set(NIL_UI_TEST_ROUTES all)
        endif()
        # What a native object is allowed to import. A freestanding or kernel
        # consumer has to supply every undefined symbol deliberately, so this
        # boundary widens only on purpose.
        if(NIL_ENABLE_LLVM)
            find_program(NIL_TEST_LLVM_NM NAMES llvm-nm llvm-nm-18
                HINTS "${LLVM_DIR}/../../../bin" "${LLVM_DIR}/../bin")
            set(NIL_SYMBOL_TOOL_ARGUMENTS)
            if(NIL_TEST_LLVM_NM)
                list(APPEND NIL_SYMBOL_TOOL_ARGUMENTS --llvm-nm "${NIL_TEST_LLVM_NM}")
            endif()
            add_test(NAME nil.native-symbol-surface
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_symbol_surface.py"
                    --compiler $<TARGET_FILE:nilcompiler> --assembler $<TARGET_FILE:nilassembler>
                    ${NIL_SYMBOL_TOOL_ARGUMENTS})
            set_tests_properties(nil.native-symbol-surface PROPERTIES
                LABELS "native;abi;rc" SKIP_RETURN_CODE 77 TIMEOUT 180)
        endif()
        if(NIL_ENABLE_LLVM)
            add_test(NAME nil.cross-target-objects
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/cross_target_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler> --assembler $<TARGET_FILE:nilassembler>)
            set_tests_properties(nil.cross-target-objects PROPERTIES
                LABELS "native;abi" SKIP_RETURN_CODE 77 TIMEOUT 180)
        endif()
        # Prove the freestanding boundary closes: object plus runtime, linked
        # with no C library and its own entry, actually runs.
        if(NIL_ENABLE_LLVM AND NOT MSVC)
            add_test(NAME nil.freestanding-export
                COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/freestanding_export_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler> --assembler $<TARGET_FILE:nilassembler>
                    --cxx "${CMAKE_CXX_COMPILER}")
            set_tests_properties(nil.freestanding-export PROPERTIES
                LABELS "native;abi;rc" SKIP_RETURN_CODE 77 TIMEOUT 180)
            add_test(NAME nil.freestanding-runtime
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/freestanding_runtime_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler> --assembler $<TARGET_FILE:nilassembler>
                    --archive $<TARGET_FILE:nilruntime_freestanding>
                    --cxx "${CMAKE_CXX_COMPILER}")
            set_tests_properties(nil.freestanding-runtime PROPERTIES
                LABELS "native;abi;runtime;rc" SKIP_RETURN_CODE 77 TIMEOUT 300)
            # The component probe uses Linux x86-64 syscalls and a high fixed
            # address. Unoptimized Clang emits short absolute BSS relocations.
            if(CMAKE_SYSTEM_NAME STREQUAL "Linux" AND NOT CMAKE_CROSSCOMPILING
               AND CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|amd64|AMD64)$"
               AND (CMAKE_CXX_COMPILER_ID STREQUAL "GNU" OR
                    CMAKE_BUILD_TYPE MATCHES "^(Release|RelWithDebInfo|MinSizeRel)$"))
                add_test(NAME nil.freestanding-boolean
                    COMMAND "${CMAKE_COMMAND}" -E env
                        "NIL_SDK=$<TARGET_FILE_DIR:nilcompiler>" "CXX=${CMAKE_CXX_COMPILER}"
                        bash "${CMAKE_CURRENT_SOURCE_DIR}/nilruntime-freestanding/tests/boolean.sh"
                        $<TARGET_FILE:nilruntime_freestanding>)
                set_tests_properties(nil.freestanding-boolean PROPERTIES
                    LABELS "native;abi;runtime;rc" TIMEOUT 60)
            endif()
        endif()
        add_test(NAME nil.ui-models
            COMMAND $<TARGET_FILE:niltest> run
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --target ${NIL_UI_TEST_ROUTES} --filter nil.std.ui.models
                "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src/ui/models.matrix")
        set_tests_properties(nil.ui-models PROPERTIES LABELS "ui;routes" TIMEOUT 60)
        set(NY_IDENTITY_TEST_ARGUMENTS)
        foreach(tool IN ITEMS nilcompiler nilinterpreter nilassembler nillinker nillsp nildebugger nilschema nilagent nilbuild niltest nilprofile nilcc)
            if(TARGET ${tool})
                list(APPEND NY_IDENTITY_TEST_ARGUMENTS --tool "${tool}=$<TARGET_FILE:${tool}>")
            endif()
        endforeach()
        add_test(
            NAME ny.release-identity
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/release_identity_tests.py"
                    --root "${CMAKE_CURRENT_SOURCE_DIR}"
                    --build-dir "${CMAKE_BINARY_DIR}"
                    ${NY_IDENTITY_TEST_ARGUMENTS}
        )
        set_tests_properties(ny.release-identity PROPERTIES LABELS "tools;release;rc" TIMEOUT 60)
        add_test(NAME nilbuild.package-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/package_contract.py"
                --builder $<TARGET_FILE:nilbuild>
                --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>)
        set_tests_properties(nilbuild.package-contract PROPERTIES
            LABELS "tools;project;rc" SKIP_RETURN_CODE 77 TIMEOUT 180)
        add_test(
            NAME nilbuild.project-contract
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/project_build_contract.py"
                    --builder $<TARGET_FILE:nilbuild>
                    --tester $<TARGET_FILE:niltest>
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --llvm "${NIL_ENABLE_LLVM}"
                    --cxx "${CMAKE_C_COMPILER}"
        )
        add_test(NAME nil.bundle-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/bundle_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>)
        set_tests_properties(nil.bundle-contract PROPERTIES LABELS "tools;interpreter;bundle" TIMEOUT 180)
        set(NIL_PROJECT_CONTRACT_TIMEOUT 180)
        if(APPLE)
            # The mixed-language contract performs multiple independently
            # fingerprinted VM/native builds; each retains its own deadline.
            set(NIL_PROJECT_CONTRACT_TIMEOUT 900)
        endif()
        add_test(NAME nilbuild.feature-project-options
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/feature_project_options.py"
                --builder $<TARGET_FILE:nilbuild> --tester $<TARGET_FILE:niltest>
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --llvm "${NIL_ENABLE_LLVM}" --cxx "${CMAKE_C_COMPILER}")
        set_tests_properties(nilbuild.feature-project-options PROPERTIES
            LABELS "tools;project;matrix;ny;typecheck" TIMEOUT "${NIL_PROJECT_CONTRACT_TIMEOUT}")
        set_tests_properties(nilbuild.project-contract PROPERTIES
            LABELS "tools;project;analysis;rc" TIMEOUT "${NIL_PROJECT_CONTRACT_TIMEOUT}")
        if(APPLE)
            # Only this contract grants the cold VM build a longer deadline.
            set_tests_properties(nilbuild.project-contract PROPERTIES TIMEOUT 1080)
        endif()
        if(UNIX)
            # exec identity, POSIX controlling terminals and FIFOs do not
            # exist on Windows. The common contract tests Windows' resident
            # parent, console cancellation and forwarded I/O/exit status.
            add_test(NAME nilbuild.project-posix-process-contract
                COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/project_build_contract.py"
                    --builder $<TARGET_FILE:nilbuild> --posix-process-only)
            set_tests_properties(nilbuild.project-posix-process-contract PROPERTIES
                LABELS "tools;project;posix;rc" TIMEOUT 60)
        endif()
        add_test(NAME nilbuild.incremental-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/incremental_build_contract.py"
                --builder $<TARGET_FILE:nilbuild> --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter> --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                # Windows only: the stand-in compiler is a Python script, and
                # there is no shebang to run it with, so the test compiles a
                # launcher. Unused on POSIX.
                --cxx "${CMAKE_C_COMPILER}"
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nilbuild.incremental-contract PROPERTIES LABELS "tools;project;rc" TIMEOUT 240)
        if(APPLE)
            # Three real builds read complete dyld cache contents. The measured
            # first Intel hash took 104 s; fake/mutation cases keep their limits.
            set_tests_properties(nilbuild.incremental-contract PROPERTIES TIMEOUT 900)
        endif()
        add_test(NAME nilbuild.compiler-identity-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/incremental_build_contract.py"
                --builder $<TARGET_FILE:nilbuild> --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter> --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                --cxx "${CMAKE_C_COMPILER}" --compiler-identity-only)
        set_tests_properties(nilbuild.compiler-identity-contract PROPERTIES LABELS "tools;project;rc" TIMEOUT 120)
        add_test(NAME nilbuild.parallel-process-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/parallel_process_contract.py"
                --root "${CMAKE_CURRENT_SOURCE_DIR}" --cxx "${CMAKE_CXX_COMPILER}")
        set_tests_properties(nilbuild.parallel-process-contract PROPERTIES LABELS "tools;project;rc" TIMEOUT 240)
        add_test(NAME nilbuild.tool-discovery-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/tool_discovery_contract.py"
                --builder $<TARGET_FILE:nilbuild> --tester $<TARGET_FILE:niltest>
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src")
        set_tests_properties(nilbuild.tool-discovery-contract PROPERTIES LABELS "tools;project;rc" TIMEOUT 180)
        if(APPLE)
            set_tests_properties(nilbuild.tool-discovery-contract PROPERTIES TIMEOUT 600)
        endif()
        add_test(NAME nil.platform.raw-byte-routes
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/raw_byte_routes_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --assembler $<TARGET_FILE:nilassembler> --linker $<TARGET_FILE:nillinker>
                --runtime $<TARGET_FILE:nilruntime> --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.platform.raw-byte-routes PROPERTIES LABELS "tools;routes;native;rc" TIMEOUT 240)
        if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
            add_test(NAME nilbuild.toolchain-inputs
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/toolchain_inputs_contract.py"
                    --root "${CMAKE_CURRENT_SOURCE_DIR}" --cxx "${CMAKE_CXX_COMPILER}" --driver "${CMAKE_CXX_COMPILER}")
            set_tests_properties(nilbuild.toolchain-inputs PROPERTIES LABELS "tools;project;rc" TIMEOUT 90)
        endif()
        add_test(NAME nilbuild.analysis-dependencies
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/analysis_dependencies.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(nilbuild.analysis-dependencies PROPERTIES LABELS "tools;analysis;project;rc" TIMEOUT 60)
        add_test(
            NAME ny.inline-assembly
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/inline_assembly.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --assembler $<TARGET_FILE:nilassembler>
                    --linker $<TARGET_FILE:nillinker>
                    --runtime $<TARGET_FILE:nilruntime>
                    --llvm "${NIL_ENABLE_LLVM}"
        )
        set_tests_properties(ny.inline-assembly PROPERTIES LABELS "routes;native" TIMEOUT 300 SKIP_RETURN_CODE 77)
        add_test(
            NAME ny.variable-scope
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/variable_scope.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
        )
        add_test(NAME nil.source-unit-checkout
            COMMAND "${Python3_EXECUTABLE}" -I "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/source_unit_checkout.py"
                    --cmake "${CMAKE_COMMAND}")
        set_tests_properties(nil.source-unit-checkout PROPERTIES LABELS "policy" TIMEOUT 60)
        add_test(
            NAME ny.repository-policy
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/repository_policy.py"
                    --root "${CMAKE_CURRENT_SOURCE_DIR}"
        )
        add_test(
            NAME ny.repository-policy-controls
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/repository_policy_tests.py"
        )
        set_tests_properties(ny.repository-policy-controls PROPERTIES LABELS "policy" TIMEOUT 30)
        add_test(
            NAME ny.sdk-qualification
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/sdk_qualification_tests.py"
        )
        set_tests_properties(ny.sdk-qualification PROPERTIES LABELS "sdk;rc" TIMEOUT 30)
        # Inspect the actual runtime archive on every host, independently of
        # LLVM availability. Unknown/malformed object members fail closed.
        add_test(NAME nil.freestanding-archive-imports
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/sdk_freestanding_imports_tests.py"
                --archive $<TARGET_FILE:nilruntime_freestanding>)
        set_tests_properties(nil.freestanding-archive-imports PROPERTIES LABELS "sdk;native;abi;rc" TIMEOUT 120)
        add_test(
            NAME ny.release-artifacts
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/release_artifact_tests.py"
        )
        set_tests_properties(ny.release-artifacts PROPERTIES LABELS "sdk;release;rc" TIMEOUT 60)
        add_test(
            NAME ny.sdk-consumer-routes
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/sdk_consumer_routes_tests.py"
        )
        set_tests_properties(ny.sdk-consumer-routes PROPERTIES LABELS "sdk;rc" TIMEOUT 30)
        add_test(
            NAME ny.tools.pipeline-artifacts
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/native_toolchain_pipeline_tests.py"
        )
        set_tests_properties(ny.tools.pipeline-artifacts PROPERTIES LABELS "tools;rc" TIMEOUT 30)
        add_test(
            NAME ny.routes.artifact-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/route_artifact_tests.py"
        )
        set_tests_properties(ny.routes.artifact-contract PROPERTIES LABELS "tools;rc" TIMEOUT 30)
        add_test(
            NAME ny.sdk-capabilities
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/sdk_capabilities_tests.py"
        )
        set_tests_properties(ny.sdk-capabilities PROPERTIES LABELS "sdk;rc" TIMEOUT 30)
        set(NIL_NATIVE_ROUTE_ARGS)
        if(NIL_ENABLE_LLVM)
            list(APPEND NIL_NATIVE_ROUTE_ARGS --native)
        endif()
        add_test(
            NAME ny.sdk-matrix-sources
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/sdk_matrix_sources_tests.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --runtime $<TARGET_FILE:nilruntime>
                    ${NIL_NATIVE_ROUTE_ARGS}
        )
        set_tests_properties(ny.sdk-matrix-sources PROPERTIES LABELS "sdk;matrix;routes;rc" TIMEOUT 180)
        add_test(
            NAME ny.collection-copy-bounds
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/collection_copy_bounds.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --llvm "${NIL_ENABLE_LLVM}"
        )
        set_tests_properties(ny.collection-copy-bounds PROPERTIES LABELS "stdlib;collections;routes;rc" TIMEOUT 180)
        add_test(
            NAME ny.numeric-sort-complexity
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/numeric_sort_complexity.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --metrics $<TARGET_FILE:ny_execution_metrics>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
        )
        set_tests_properties(ny.numeric-sort-complexity PROPERTIES LABELS "stdlib;sorting;interpreter;rc" TIMEOUT 120)
        set(NIL_MEMORY_LIMIT_ARGUMENTS)
        if(WIN32)
            add_executable(nil_native_memory_limiter tests/tools/native_memory_limiter.cpp)
            target_compile_features(nil_native_memory_limiter PRIVATE cxx_std_17)
            set(NIL_MEMORY_LIMIT_ARGUMENTS --memory-launcher $<TARGET_FILE:nil_native_memory_limiter>)
            add_test(NAME nil.native-memory-limit-contract COMMAND nil_native_memory_limiter --self-test)
            set_tests_properties(nil.native-memory-limit-contract PROPERTIES LABELS "native;memory;rc" TIMEOUT 60)
        elseif(APPLE)
            # A requested-allocation retention oracle for these exact native
            # fixtures. This is distinct from Linux AS and Windows commit caps.
            add_library(nil_darwin_native_heap_budget SHARED tests/darwin_native_heap_budget.c)
            add_executable(nil_darwin_native_heap_budget_control tests/darwin_native_heap_budget_control.c)
            foreach(nil_heap_target IN ITEMS nil_darwin_native_heap_budget nil_darwin_native_heap_budget_control)
                target_compile_features(${nil_heap_target} PRIVATE c_std_11)
                target_compile_options(${nil_heap_target} PRIVATE -fno-builtin -Wall -Wextra -Werror -mmacosx-version-min=14.0)
                target_link_options(${nil_heap_target} PRIVATE -mmacosx-version-min=14.0)
            endforeach()
            set(NIL_MEMORY_LIMIT_ARGUMENTS
                --heap-budget-library $<TARGET_FILE:nil_darwin_native_heap_budget>
                --heap-budget-control $<TARGET_FILE:nil_darwin_native_heap_budget_control>
                --output-parent "${CMAKE_BINARY_DIR}/test-evidence")
        endif()
        add_test(
            NAME ny.native-managed-lifetime
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_managed_lifetime.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --llvm "${NIL_ENABLE_LLVM}"
                    ${NIL_MEMORY_LIMIT_ARGUMENTS}
        )
        set_tests_properties(ny.native-managed-lifetime PROPERTIES LABELS "native;rc" SKIP_RETURN_CODE 77 TIMEOUT 150)
        add_test(NAME ny.ownership-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/ownership_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(ny.ownership-contract PROPERTIES LABELS "typecheck;ownership;rc" TIMEOUT 120)
        add_test(NAME nil.trait-reflection
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/trait_reflection.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(nil.trait-reflection PROPERTIES LABELS "matrix;ny;traits;analysis" TIMEOUT 60)
        add_test(NAME nil.trait-members
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/trait_members.py"
                --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>
                ${NIL_NATIVE_ROUTE_ARGS})
        set_tests_properties(nil.trait-members PROPERTIES LABELS "matrix;ny;traits;routes;typecheck" TIMEOUT 180)
        add_test(NAME nil.trait-projections
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/trait_projections.py"
                --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>
                ${NIL_NATIVE_ROUTE_ARGS})
        set_tests_properties(nil.trait-projections PROPERTIES LABELS "matrix;ny;traits;routes;typecheck" TIMEOUT 180)
        add_test(NAME nil.trait-module-identity
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/trait_module_identity.py"
                --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>
                ${NIL_NATIVE_ROUTE_ARGS})
        set_tests_properties(nil.trait-module-identity PROPERTIES LABELS "matrix;ny;traits;routes;modules" TIMEOUT 240)
        add_test(NAME nil.effect-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/effect_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>
                ${NIL_NATIVE_ROUTE_ARGS})
        set_tests_properties(nil.effect-contract PROPERTIES LABELS "matrix;ny;effects;routes;typecheck" TIMEOUT 180)
        add_test(NAME nil.ownership-branches
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/ownership_branches.py"
                --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>
                ${NIL_NATIVE_ROUTE_ARGS})
        set_tests_properties(nil.ownership-branches PROPERTIES LABELS "matrix;ny;ownership;routes;typecheck" TIMEOUT 180)
        add_test(NAME ny.native-owned-lifetime
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_owned_lifetime.py"
                --compiler $<TARGET_FILE:nilcompiler> --llvm "${NIL_ENABLE_LLVM}"
                ${NIL_MEMORY_LIMIT_ARGUMENTS})
        set_tests_properties(ny.native-owned-lifetime PROPERTIES LABELS "native;ownership;rc" SKIP_RETURN_CODE 77 TIMEOUT 240)
        if(APPLE)
            # Includes independent allocator controls and a second execution of
            # each unchanged native fixture with real frees deliberately withheld.
            set_tests_properties(ny.native-managed-lifetime PROPERTIES TIMEOUT 240)
            set_tests_properties(ny.native-owned-lifetime PROPERTIES TIMEOUT 360)
        endif()
        # Matrix lexer conformance: the sample corpus must tokenise clean, and
        # each negative fixture must be rejected for the stated reason.
        add_executable(matrix_lex_dump tests/matrix/lex_dump.cpp)
        target_link_libraries(matrix_lex_dump PRIVATE nilcompiler_core)
        add_test(NAME matrix.lexer
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/run_lexer_tests.py"
                    --tool $<TARGET_FILE:matrix_lex_dump>
                    --root "${CMAKE_CURRENT_SOURCE_DIR}")
        set_tests_properties(matrix.lexer PROPERTIES LABELS "matrix;lexer" TIMEOUT 60)
        add_test(NAME matrix.annotations
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/annotation_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(matrix.annotations PROPERTIES LABELS "matrix;reflection;routes" TIMEOUT 180)
        add_test(NAME nil.switch-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/switch_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --debugger $<TARGET_FILE:nildebugger>
                    --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.switch-contract PROPERTIES LABELS "matrix;ny;routes;typecheck;debugger" TIMEOUT 240)
        add_test(NAME nil.anything-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/anything_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.anything-contract PROPERTIES LABELS "matrix;ny;routes;typecheck" TIMEOUT 240)
        add_test(NAME niltest.compiler-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/niltest_compiler_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(niltest.compiler-contract PROPERTIES LABELS "matrix;ny;testing;routes" TIMEOUT 240)
        add_test(NAME niltest.source-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/niltest_source_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(niltest.source-contract PROPERTIES LABELS "matrix;ny;testing;routes" TIMEOUT 240)
        add_test(NAME niltest.harness-inputs
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/niltest_harness_inputs.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(niltest.harness-inputs PROPERTIES LABELS "ny;testing;routes" TIMEOUT 240)
        add_test(NAME nil.platform-builds
            COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/platform_builds.py"
                --linker $<TARGET_FILE:nillinker> --runtime $<TARGET_FILE:nilruntime>
                --compiler $<TARGET_FILE:nilcompiler> --builder $<TARGET_FILE:nilbuild>
                --interpreter $<TARGET_FILE:nilinterpreter> --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.platform-builds PROPERTIES LABELS "ny;matrix;hive;project;targets" TIMEOUT 600)
        if(APPLE)
            set_tests_properties(nil.platform-builds PROPERTIES TIMEOUT 1800)
        endif()
        if(NIL_ENABLE_LLVM AND CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|AMD64|amd64)$")
            set(NIL_SCALAR_OBJDUMP_FALLBACK)
            if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
                set(NIL_SCALAR_OBJDUMP_FALLBACK objdump)
            endif()
            find_program(NIL_SCALAR_OBJDUMP NAMES llvm-objdump llvm-objdump-22 llvm-objdump-21
                llvm-objdump-20 llvm-objdump-19 llvm-objdump-18 ${NIL_SCALAR_OBJDUMP_FALLBACK} HINTS "${LLVM_TOOLS_BINARY_DIR}")
            if(NIL_SCALAR_OBJDUMP)
                add_test(NAME nil.general-registers
                    COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/general_registers.py"
                        --compiler $<TARGET_FILE:nilcompiler> --assembler $<TARGET_FILE:nilassembler>
                        --objdump "${NIL_SCALAR_OBJDUMP}")
                set_tests_properties(nil.general-registers PROPERTIES LABELS "ny;native;abi;targets" TIMEOUT 180)
            endif()
        endif()
        add_test(NAME nil.fault-report
            COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/fault_report.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(nil.fault-report PROPERTIES LABELS "ny;faults;analysis" TIMEOUT 180)
        add_test(NAME nil.fault-report-frontends
            COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/fault_report_frontends.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.fault-report-frontends PROPERTIES LABELS "ny;matrix;hive;routes;faults" TIMEOUT 300)
        add_test(NAME nil.refinement-invariants
            COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/refinement_invariants.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(nil.refinement-invariants PROPERTIES LABELS "ny;typecheck" TIMEOUT 180)
        add_test(NAME nil.refinement-frontends
            COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/refinement_frontends.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.refinement-frontends PROPERTIES LABELS "ny;matrix;hive;routes;typecheck" TIMEOUT 300)
        foreach(test IN ITEMS properties clock services)
            add_test(NAME niltest.${test}
                COMMAND "${Python3_EXECUTABLE}" -B "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/niltest_${test}.py"
                    --tester $<TARGET_FILE:niltest> --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter> --llvm "${NIL_ENABLE_LLVM}")
            set_tests_properties(niltest.${test} PROPERTIES LABELS "matrix;ny;testing;routes" TIMEOUT 240)
        endforeach()
        add_test(NAME niltest.process-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/niltest_process_contract.py"
                --tester $<TARGET_FILE:niltest> --cxx "${CMAKE_C_COMPILER}")
        set_tests_properties(niltest.process-contract PROPERTIES LABELS "testing;process" TIMEOUT 240)
        function(add_hive_test name script)
            add_test(NAME hive.${name}
                COMMAND "${Python3_EXECUTABLE}" -B
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/hive/${script}.py" ${ARGN})
            set_tests_properties(hive.${name} PROPERTIES LABELS "hive;routes" TIMEOUT 180)
        endfunction()
        set(HIVE_ROUTES --compiler $<TARGET_FILE:nilcompiler>
            --interpreter $<TARGET_FILE:nilinterpreter> --llvm "${NIL_ENABLE_LLVM}")
        set(HIVE_TOOLS ${HIVE_ROUTES} --assembler $<TARGET_FILE:nilassembler>)
        add_hive_test(diff diff ${HIVE_TOOLS})
        add_hive_test(writer writer_integration ${HIVE_TOOLS})
        add_hive_test(scratchpad scratchpad --assembler $<TARGET_FILE:nilassembler>)
        add_hive_test(scratchpad-execution scratchpad_execution ${HIVE_TOOLS})
        add_hive_test(shared-literals shared_literals ${HIVE_TOOLS})
        add_hive_test(hoisted-literals hoisted_literals ${HIVE_TOOLS})
        add_hive_test(spans spans ${HIVE_TOOLS})
        add_hive_test(authoring authoring ${HIVE_ROUTES})
        add_hive_test(effects effects ${HIVE_TOOLS})
        set(hive_writer_mode)
        if(NIL_ENABLE_LLVM)
            set(hive_writer_mode --native)
        endif()
        add_test(NAME nilstd.hive
            COMMAND "${Python3_EXECUTABLE}" -I -B
                "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/tests/hive/run.py"
                "$<TARGET_FILE_DIR:nilcompiler>" --hive-path "${CMAKE_CURRENT_SOURCE_DIR}"
                ${hive_writer_mode})
        set_tests_properties(nilstd.hive PROPERTIES LABELS "hive;routes;nilstd" TIMEOUT 240)
        add_hive_test(deferred deferred ${HIVE_TOOLS})
        add_hive_test(frame-window frame_window)
        add_hive_test(choices choices ${HIVE_TOOLS})
        add_hive_test(strict-conditions strict_conditions ${HIVE_TOOLS})
        add_hive_test(author-calls author_calls ${HIVE_TOOLS} --tester $<TARGET_FILE:niltest>)
        add_hive_test(eager-calls eager_calls --assembler $<TARGET_FILE:nilassembler>)
        add_hive_test(calls calls --assembler $<TARGET_FILE:nilassembler>)
        add_hive_test(origins origins --assembler $<TARGET_FILE:nilassembler>)
        add_hive_test(origin-queries origin_queries --assembler $<TARGET_FILE:nilassembler>)
        add_hive_test(profile profile_nodes ${HIVE_TOOLS} --profiler $<TARGET_FILE:nilprofile>)
        add_hive_test(profile-comparison profile_comparison --profiler $<TARGET_FILE:nilprofile>)
        add_hive_test(profile-summary profile_summary ${HIVE_TOOLS} --profiler $<TARGET_FILE:nilprofile>)
        add_hive_test(roundtrip roundtrip --assembler $<TARGET_FILE:nilassembler>)
        add_hive_test(analysis analysis --compiler $<TARGET_FILE:nilcompiler>)
        add_hive_test(objects objects ${HIVE_TOOLS})
        add_hive_test(cross-calls cross_calls ${HIVE_ROUTES})
        add_hive_test(inline inline ${HIVE_ROUTES})
        if(UNIX)
            add_hive_test(live live ${HIVE_TOOLS})
            add_hive_test(live-output live_output ${HIVE_TOOLS})
            add_hive_test(live-profile live_profile ${HIVE_TOOLS})
            add_hive_test(live-state live_state ${HIVE_TOOLS})
            add_hive_test(live-tune live_tune ${HIVE_TOOLS})
            add_hive_test(live-checkpoint live_checkpoint ${HIVE_TOOLS})
            add_hive_test(probe-regression probe_regression ${HIVE_TOOLS} --profiler $<TARGET_FILE:nilprofile>)
            add_hive_test(probe-trace probe_trace ${HIVE_TOOLS} --profiler $<TARGET_FILE:nilprofile>)
            add_hive_test(visit-diff visit_diff ${HIVE_TOOLS} --profiler $<TARGET_FILE:nilprofile>)
            add_hive_test(visit-causes visit_causes ${HIVE_TOOLS} --profiler $<TARGET_FILE:nilprofile>)
            add_hive_test(visit-paths visit_paths ${HIVE_TOOLS} --profiler $<TARGET_FILE:nilprofile>)
            add_hive_test(visit-arithmetic visit_arithmetic ${HIVE_TOOLS} --profiler $<TARGET_FILE:nilprofile>)
            add_hive_test(visit-returns visit_returns ${HIVE_TOOLS} --profiler $<TARGET_FILE:nilprofile>)
            add_hive_test(visit-chains visit_chains ${HIVE_TOOLS} --profiler $<TARGET_FILE:nilprofile>)
            add_hive_test(live-buffer live_buffer ${HIVE_TOOLS})
            add_hive_test(live-policy live_policy ${HIVE_TOOLS})
            add_hive_test(live-journal live_journal ${HIVE_TOOLS})
            add_test(NAME hive.journal-locks COMMAND "${Python3_EXECUTABLE}" -B
                "${CMAKE_CURRENT_SOURCE_DIR}/hive/tests/test_journal_locks.py")
            set_tests_properties(hive.journal-locks PROPERTIES LABELS "hive;routes" TIMEOUT 60)
            add_hive_test(recover-cli recover_cli ${HIVE_TOOLS})
            if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
                add_hive_test(live-ui live_ui ${HIVE_TOOLS} --xvfb "${NIL_UI_XVFB}")
                set_tests_properties(hive.live-ui PROPERTIES SKIP_RETURN_CODE 77 LABELS "ui;hive;routes")
            endif()
            add_hive_test(live-session live_session ${HIVE_TOOLS})
            add_hive_test(live-rerun live_rerun ${HIVE_TOOLS})
            add_hive_test(live-wire live_wire ${HIVE_TOOLS})
            add_hive_test(live-values live_values ${HIVE_TOOLS})
        endif()
        add_hive_test(graph graph_execution ${HIVE_TOOLS})
        add_hive_test(choose choose ${HIVE_TOOLS})
        add_hive_test(state state ${HIVE_TOOLS})
        add_hive_test(graph-values graph_values ${HIVE_TOOLS})
        add_hive_test(pack-bgr24 pack_bgr24 ${HIVE_TOOLS})
        add_hive_test(data-graph data_graph ${HIVE_TOOLS})
        add_hive_test(data-archive data_archive)
        add_hive_test(data-ranges data_ranges ${HIVE_TOOLS})
        add_hive_test(aiff-view aiff_view)
        add_hive_test(y4m-view y4m_view)
        add_hive_test(text-view text_view)
        add_hive_test(media-watch media_watch ${HIVE_TOOLS})
        add_hive_test(avi-view avi_view)
        add_hive_test(wav-view wav_view)
        add_hive_test(asset-views asset_views ${HIVE_TOOLS})
        add_hive_test(graph-operators graph_operators ${HIVE_TOOLS})
        add_hive_test(short-circuit short_circuit ${HIVE_TOOLS})
        add_hive_test(graph-faults graph_faults ${HIVE_TOOLS})
        add_hive_test(slice slice ${HIVE_TOOLS})
        add_hive_test(splice splice ${HIVE_TOOLS})
        add_hive_test(test-graphs test_graphs ${HIVE_TOOLS} --tester $<TARGET_FILE:niltest>)
        add_hive_test(editor editor_integration ${HIVE_TOOLS})
        add_hive_test(debug debug --compiler $<TARGET_FILE:nilcompiler>
            --assembler $<TARGET_FILE:nilassembler> --debugger $<TARGET_FILE:nildebugger>)
        add_hive_test(nil-interop nil_interop ${HIVE_TOOLS}
            --linker $<TARGET_FILE:nillinker> --runtime $<TARGET_FILE:nilruntime>)
        add_hive_test(sdk sdk_packaging)
        add_hive_test(patterns patterns ${HIVE_TOOLS})
        add_hive_test(systems systems ${HIVE_TOOLS})
        add_hive_test(expressions expressions ${HIVE_TOOLS})
        add_hive_test(proofs proofs --compiler $<TARGET_FILE:nilcompiler>
            --interpreter $<TARGET_FILE:nilinterpreter> --assembler $<TARGET_FILE:nilassembler>
            ${NIL_PROOF_TEST_ARGS})
        # Matrix execution conformance: each page lowers to NIL and runs on the
        # interpreter with exact expected output. Acceptance is covered by the
        # lexer test; this checks that the lowering means what the surface says.
        add_test(NAME matrix.execution
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/run_execution_tests.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --root "${CMAKE_CURRENT_SOURCE_DIR}")
        set_tests_properties(matrix.execution PROPERTIES LABELS "matrix;routes" TIMEOUT 120)
        # The whole sample corpus, not just the pages promoted into
        # tests/matrix/execution. The samples are what the design documents
        # point at, so a page that stops compiling is a documentation bug as
        # much as a compiler one.
        add_test(NAME matrix.samples
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/run_sample_corpus.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --root "${CMAKE_CURRENT_SOURCE_DIR}")
        set_tests_properties(matrix.samples PROPERTIES LABELS "matrix;routes" TIMEOUT 180)
        # The network intrinsics, against a real peer. A socket cannot be
        # checked by comparing stdout, because the interesting behaviour is
        # what the other end of the connection sees: the test runs a Matrix
        # page as a process and plays the other side from Python. It covers
        # the cases a simpler fixture passes without exercising -- an opaque
        # handle refusing a number it never issued, a leaked listener whose
        # port the runtime still has to release, a read deadline expiring, and
        # a peer that vanishes mid-write being reported rather than killing
        # the process.
        add_test(NAME net.socket-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/net_socket_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --root "${CMAKE_CURRENT_SOURCE_DIR}")
        set_tests_properties(net.socket-contract PROPERTIES LABELS "net;routes;rc" TIMEOUT 300)
        if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
            add_library(nil_net_interfaces_fixture SHARED tests/net_interfaces_fixture.cpp)
            target_compile_features(nil_net_interfaces_fixture PRIVATE cxx_std_17)
            add_test(NAME net.interface-addresses-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/net_interfaces_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}" --fixture $<TARGET_FILE:nil_net_interfaces_fixture>)
            set_tests_properties(net.interface-addresses-contract PROPERTIES LABELS "net;routes" TIMEOUT 30)
            add_test(NAME net.private-unix-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/net_local_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}")
            set_tests_properties(net.private-unix-contract PROPERTIES LABELS "net;routes;rc" TIMEOUT 90)
            add_test(NAME net.verified-unix-stream-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/net_verified_unix_stream_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}")
            set_tests_properties(net.verified-unix-stream-contract PROPERTIES LABELS "net;routes;rc" TIMEOUT 90)
        endif()
        if(NIL_ENABLE_OPENSSL_TLS)
            find_program(NIL_TEST_OPENSSL_EXECUTABLE openssl REQUIRED)
            add_test(NAME net.verified-tls-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/net_tls_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}"
                        --openssl "${NIL_TEST_OPENSSL_EXECUTABLE}")
            set_tests_properties(net.verified-tls-contract PROPERTIES LABELS "net;routes" TIMEOUT 90)
            add_test(NAME net.inbound-tls-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/net_inbound_tls_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}"
                        --openssl "${NIL_TEST_OPENSSL_EXECUTABLE}")
            set_tests_properties(net.inbound-tls-contract PROPERTIES LABELS "net;routes" TIMEOUT 90)
            add_test(NAME net.tls-identity-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/tls_identity_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}"
                        --openssl "${NIL_TEST_OPENSSL_EXECUTABLE}")
            set_tests_properties(net.tls-identity-contract PROPERTIES LABELS "net;security" TIMEOUT 30)
        endif()
        if(NIL_ENABLE_DESKTOP_INHIBIT)
            find_program(NIL_TEST_DBUS_RUN_SESSION dbus-run-session)
            execute_process(COMMAND "${Python3_EXECUTABLE}" -c "from gi.repository import Gio"
                            RESULT_VARIABLE NIL_TEST_DESKTOP_GIO OUTPUT_QUIET ERROR_QUIET)
            if(NIL_TEST_DBUS_RUN_SESSION AND NIL_TEST_DESKTOP_GIO EQUAL 0)
                add_test(NAME system.desktop-inhibit-contract
                    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/desktop_inhibit_contract.py"
                            --compiler $<TARGET_FILE:nilcompiler>
                            --interpreter $<TARGET_FILE:nilinterpreter>)
                set_tests_properties(system.desktop-inhibit-contract PROPERTIES LABELS "system;routes" TIMEOUT 70)
            endif()
        endif()
        if(NIL_ENABLE_LIBSECRET_KEYRING)
            find_program(NIL_TEST_DBUS_RUN_SESSION dbus-run-session)
            find_program(NIL_TEST_GDBUS gdbus)
            find_program(NIL_TEST_GNOME_KEYRING_DAEMON gnome-keyring-daemon)
            if(NIL_TEST_DBUS_RUN_SESSION AND NIL_TEST_GDBUS AND NIL_TEST_GNOME_KEYRING_DAEMON)
                add_test(NAME security.keyring-contract
                    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/keyring_contract.py"
                            --compiler $<TARGET_FILE:nilcompiler>
                            --interpreter $<TARGET_FILE:nilinterpreter>
                            --root "${CMAKE_CURRENT_SOURCE_DIR}"
                            --dbus-run-session "${NIL_TEST_DBUS_RUN_SESSION}"
                            --daemon "${NIL_TEST_GNOME_KEYRING_DAEMON}")
                set_tests_properties(security.keyring-contract PROPERTIES LABELS "security;routes" TIMEOUT 90)
            endif()
        endif()
        if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
            add_test(NAME process.interpreter-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/process_interpreter_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}")
            set_tests_properties(process.interpreter-contract PROPERTIES LABELS "process;routes" TIMEOUT 45 SKIP_RETURN_CODE 77)
            add_test(NAME process.logged-detached-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/logged_detached_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}")
            set_tests_properties(process.logged-detached-contract PROPERTIES LABELS "process;routes" TIMEOUT 30 SKIP_RETURN_CODE 77)
            add_test(NAME io.filesystem-space-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/filesystem_space_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}")
            set_tests_properties(io.filesystem-space-contract PROPERTIES LABELS "io;routes" TIMEOUT 30)
            add_test(NAME io.rooted-workspace-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/rooted_workspace_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}")
            set_tests_properties(io.rooted-workspace-contract PROPERTIES LABELS "io;routes" TIMEOUT 60)
            add_test(NAME io.rooted-workspace-probe-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/rooted_workspace_probe_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>)
            set_tests_properties(io.rooted-workspace-probe-contract PROPERTIES LABELS "io;routes" TIMEOUT 60)
            add_test(NAME nil.module-inspection
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/nil_module_inspection.py"
                        --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>)
            set_tests_properties(nil.module-inspection PROPERTIES LABELS "tools;routes" TIMEOUT 90)
            add_test(NAME io.rooted-workspace-glob-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/rooted_workspace_glob_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}")
            set_tests_properties(io.rooted-workspace-glob-contract PROPERTIES LABELS "io;routes" TIMEOUT 60)
            add_test(NAME io.rooted-workspace-text-search-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/rooted_workspace_text_search_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}")
            set_tests_properties(io.rooted-workspace-text-search-contract PROPERTIES LABELS "io;routes" TIMEOUT 60)
            add_test(NAME io.rooted-workspace-mutations-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/rooted_workspace_mutations_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}")
            set_tests_properties(io.rooted-workspace-mutations-contract PROPERTIES LABELS "io;routes" TIMEOUT 60)
            add_test(NAME io.zlib-stream-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/zlib_stream_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}")
            set_tests_properties(io.zlib-stream-contract PROPERTIES LABELS "io;routes" TIMEOUT 30 SKIP_RETURN_CODE 77)
            add_test(NAME io.rooted-file-stage-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/rooted_file_stage_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}")
            set_tests_properties(io.rooted-file-stage-contract PROPERTIES LABELS "io;routes" TIMEOUT 60)
        endif()
        add_test(NAME nil.file-modified-at-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/file_modified_at_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --nilstd "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --llvm "${NIL_ENABLE_LLVM}"
                    --output-parent "${CMAKE_BINARY_DIR}/test-evidence")
        set_tests_properties(nil.file-modified-at-contract PROPERTIES LABELS "io;routes;rc" TIMEOUT 180)
        add_test(NAME nil.rooted-file-snapshot-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/rooted_file_snapshot_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --nilstd "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --llvm "${NIL_ENABLE_LLVM}"
                    --output-parent "${CMAKE_BINARY_DIR}/test-evidence")
        set_tests_properties(nil.rooted-file-snapshot-contract PROPERTIES LABELS "io;routes;rc" TIMEOUT 360)
        add_test(NAME nillsp.semantic-protocol
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_semantic_protocol.py"
                    --lsp $<TARGET_FILE:nillsp>)
        set_tests_properties(nillsp.semantic-protocol PROPERTIES LABELS "lsp;rc" TIMEOUT 30)
        add_test(NAME nillsp.matrix-protocol
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/lsp_matrix_protocol.py"
                    --lsp $<TARGET_FILE:nillsp>)
        set_tests_properties(nillsp.matrix-protocol PROPERTIES LABELS "lsp;matrix" TIMEOUT 30)
        add_test(NAME ny.class-execution
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/class_execution.py"
                    --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(ny.class-execution PROPERTIES LABELS "typecheck;rc" TIMEOUT 60)
        add_test(NAME ny.class-polymorphism
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/class_polymorphism.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>)
        set_tests_properties(ny.class-polymorphism PROPERTIES LABELS "typecheck;rc" TIMEOUT 120)
        add_test(NAME ny.reference-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/reference_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>)
        set_tests_properties(ny.reference-contract PROPERTIES LABELS "typecheck;rc" TIMEOUT 120)
        add_test(NAME ny.tools.context-manifest
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/context_manifest.py"
                --compiler $<TARGET_FILE:nilcompiler>
                --assembler $<TARGET_FILE:nilassembler>
                --linker $<TARGET_FILE:nillinker>
                --runtime $<TARGET_FILE:nilruntime>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(ny.tools.context-manifest PROPERTIES LABELS "tools;rc" TIMEOUT 180)

        add_test(NAME nil.tools.context-registration
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/context_registration.py"
                --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>)
        set_tests_properties(nil.tools.context-registration PROPERTIES LABELS "tools;codegen" TIMEOUT 180)

        add_test(NAME ny.concurrency-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/concurrency_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>
                --assembler $<TARGET_FILE:nilassembler>
                --linker $<TARGET_FILE:nillinker>
                --runtime $<TARGET_FILE:nilruntime>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(ny.concurrency-contract PROPERTIES LABELS "concurrency;rc" TIMEOUT 180)

        add_test(NAME ny.fault-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/fault_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(ny.fault-contract PROPERTIES LABELS "typecheck;rc" TIMEOUT 90)
        add_test(NAME nilcompiler.input-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/compiler_inputs.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(nilcompiler.input-contract PROPERTIES LABELS "tools;rc" TIMEOUT 60)
        add_test(NAME matrix.submission-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix_submission_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(matrix.submission-contract PROPERTIES LABELS "matrix;shell;rc" TIMEOUT 90)
        add_test(NAME matrix.session-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix_session_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(matrix.session-contract PROPERTIES LABELS "matrix;shell;rc" TIMEOUT 90)
        add_test(
            NAME ny.scalar-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/scalar_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --llvm "${NIL_ENABLE_LLVM}"
        )
        set_tests_properties(ny.scalar-contract PROPERTIES LABELS "routes;rc" TIMEOUT 240)
        add_test(
            NAME ny.println-contract
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/println_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --llvm "${NIL_ENABLE_LLVM}"
        )
        set_tests_properties(ny.println-contract PROPERTIES LABELS "routes;rc" TIMEOUT 120)
        add_test(
            NAME ny.assignment-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/assignment_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
        )
        set_tests_properties(ny.assignment-contract PROPERTIES LABELS "typecheck;rc" TIMEOUT 60)
        add_test(
            NAME ny.trait-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/trait_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
        )
        set_tests_properties(ny.trait-contract PROPERTIES LABELS "typecheck;rc" TIMEOUT 120)
        add_test(
            NAME ny.cast-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/cast_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --llvm "${NIL_ENABLE_LLVM}"
        )
        set_tests_properties(ny.cast-contract PROPERTIES LABELS "routes;rc" TIMEOUT 240)
        add_test(
            NAME ny.scalar-boundaries
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/scalar_boundaries.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --llvm "${NIL_ENABLE_LLVM}"
        )
        set_tests_properties(ny.scalar-boundaries PROPERTIES LABELS "routes;rc" TIMEOUT 120)
        add_test(NAME nil.class-result
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/class_result.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" ${NIL_NATIVE_ROUTE_ARGS})
        set_tests_properties(nil.class-result PROPERTIES LABELS "matrix;ny;classes;routes;typecheck" TIMEOUT 240)
        add_test(
            NAME ny.class-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/class_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
        )
        set_tests_properties(ny.class-contract PROPERTIES LABELS "typecheck;rc" TIMEOUT 120)
        add_test(
            NAME ny.time-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/time_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
        )
        set_tests_properties(ny.time-contract PROPERTIES LABELS "routes;rc" TIMEOUT 120)
        set_tests_properties(
            ny.repository-policy
            PROPERTIES LABELS "policy"
        )

        add_test(
            NAME ny.sdk-publish-concurrency
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/publish_sdk_concurrency.py"
                    --publisher "${CMAKE_CURRENT_SOURCE_DIR}/scripts/publish-sdk.py"
        )
        set_tests_properties(
            ny.sdk-publish-concurrency
            PROPERTIES
                LABELS "sdk;concurrency"
                SKIP_RETURN_CODE 77
                TIMEOUT 30
        )

        add_test(
            NAME ny.sdk-native-archive-validation
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/sdk_native_archive_validation.py"
                    --package-script "${CMAKE_CURRENT_SOURCE_DIR}/scripts/package-sdk.py"
                    --validator-script "${CMAKE_CURRENT_SOURCE_DIR}/scripts/validate-sdk.py"
                    --archive $<TARGET_FILE:nilruntime>
        )
        set_tests_properties(
            ny.sdk-native-archive-validation
            PROPERTIES
                LABELS "sdk;native;security"
                TIMEOUT 30
        )

        add_test(
            NAME ny.native-output-private-staging
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/native_output_staging.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/route_smoke.ny"
        )
        set_tests_properties(
            ny.native-output-private-staging
            PROPERTIES
                LABELS "native;aot;security"
                SKIP_RETURN_CODE 77
                TIMEOUT 180
        )

        if(TARGET nilassembler AND TARGET nillinker)
            add_test(
                NAME ny.global-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/global_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --assembler $<TARGET_FILE:nilassembler>
                        --linker $<TARGET_FILE:nillinker>
                        --runtime $<TARGET_FILE:nilruntime>
                        --nilstd "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                        --llvm "${NIL_ENABLE_LLVM}"
            )
            set_tests_properties(ny.global-contract PROPERTIES LABELS "routes;rc" TIMEOUT 180)
            add_test(
                NAME ny.native-array-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_array_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --assembler $<TARGET_FILE:nilassembler>
                        --linker $<TARGET_FILE:nillinker>
                        --runtime $<TARGET_FILE:nilruntime>
            )
            set_tests_properties(ny.native-array-contract PROPERTIES
                LABELS "routes;native;rc" SKIP_RETURN_CODE 77 TIMEOUT 180)
            if(NIL_ENABLE_LLVM)
                add_test(
                    NAME ny.native-fault-provenance
                    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_fault_provenance.py"
                            --interpreter $<TARGET_FILE:nilinterpreter>
                            --assembler $<TARGET_FILE:nilassembler>
                            --linker $<TARGET_FILE:nillinker>
                            --runtime $<TARGET_FILE:nilruntime>
                )
                set_tests_properties(ny.native-fault-provenance PROPERTIES
                    LABELS "routes;native;rc" TIMEOUT 240)
            endif()
            add_test(
                NAME ny.tools.native-nil-validation
                COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_nil_validation.py"
                        --assembler $<TARGET_FILE:nilassembler>
                        --linker $<TARGET_FILE:nillinker>
                        --runtime $<TARGET_FILE:nilruntime>
            )
            set_tests_properties(ny.tools.native-nil-validation PROPERTIES
                LABELS "tools;native" SKIP_RETURN_CODE 77 TIMEOUT 120)
            add_test(
                NAME ny.tools.native-string-escape-parity
                COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_toolchain_pipeline.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --assembler $<TARGET_FILE:nilassembler>
                        --linker $<TARGET_FILE:nillinker>
                        --runtime $<TARGET_FILE:nilruntime>
                        --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-string-escape-parity.ny"
                        --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-string-escape-parity.stdout"
                        --work-dir "${CMAKE_CURRENT_BINARY_DIR}/tests/tools"
            )
            set_tests_properties(ny.tools.native-string-escape-parity PROPERTIES
                LABELS "tools;native" SKIP_RETURN_CODE 77 TIMEOUT 240)
            add_test(
                NAME ny.tools.lexical-storage
                COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_toolchain_pipeline.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --assembler $<TARGET_FILE:nilassembler>
                        --linker $<TARGET_FILE:nillinker>
                        --runtime $<TARGET_FILE:nilruntime>
                        --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/lexical-storage.ny"
                        --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/lexical-storage.stdout"
                        --work-dir "${CMAKE_CURRENT_BINARY_DIR}/tests/tools"
            )
            set_tests_properties(ny.tools.lexical-storage PROPERTIES
                LABELS "tools;native" SKIP_RETURN_CODE 77 TIMEOUT 240)
            add_test(
                NAME ny.tools.call-return-contract
                COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_toolchain_pipeline.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --assembler $<TARGET_FILE:nilassembler>
                        --linker $<TARGET_FILE:nillinker>
                        --runtime $<TARGET_FILE:nilruntime>
                        --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/call-return-contract.ny"
                        --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/call-return-contract.stdout"
                        --work-dir "${CMAKE_CURRENT_BINARY_DIR}/tests/tools"
            )
            set_tests_properties(ny.tools.call-return-contract PROPERTIES
                LABELS "tools;native" SKIP_RETURN_CODE 77 TIMEOUT 240)
            add_test(NAME ny.tools.owned-buffers
                COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_toolchain_pipeline.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --assembler $<TARGET_FILE:nilassembler>
                    --linker $<TARGET_FILE:nillinker>
                    --runtime $<TARGET_FILE:nilruntime>
                    --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/owned-buffers.ny"
                    --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/owned-buffers.stdout"
                    --work-dir "${CMAKE_CURRENT_BINARY_DIR}/tests/tools")
            set_tests_properties(ny.tools.owned-buffers PROPERTIES
                LABELS "tools;native;ownership;rc" SKIP_RETURN_CODE 77 TIMEOUT 240)
            foreach(ny_rc_fixture IN ITEMS parallel-map native-expression-joins user-function-dispatch scalar-cast-contract scalar-arithmetic-contract assignment-contract trait-contract trait-associated match-literal-contract cast-identity-contract native-time-contract native-nested-reference reference-handles scalar-array-parity native-global-contract stl-array-primitives native-scalar-fields module-global-contract native-managed-lifetime class-execution class-polymorphism fault-control-flow fault-nominal-identity fault-managed-lifetime native-struct-abi native-generic-enum-construction native-math-intrinsic-module)
                add_test(
                    NAME ny.tools.${ny_rc_fixture}
                    COMMAND "${Python3_EXECUTABLE}"
                            "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_toolchain_pipeline.py"
                            --compiler $<TARGET_FILE:nilcompiler>
                            --assembler $<TARGET_FILE:nilassembler>
                            --linker $<TARGET_FILE:nillinker>
                            --runtime $<TARGET_FILE:nilruntime>
                            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_rc_fixture}.ny"
                            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_rc_fixture}.stdout"
                            --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                            --work-dir "${CMAKE_CURRENT_BINARY_DIR}/tests/tools"
                )
                set_tests_properties(ny.tools.${ny_rc_fixture} PROPERTIES
                    LABELS "tools;native;rc" SKIP_RETURN_CODE 77 TIMEOUT 240)
            endforeach()
            add_test(
                NAME ny.tools.native-fault-prefix
                COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_fault_pipeline.py"
                        --assembler $<TARGET_FILE:nilassembler>
                        --linker $<TARGET_FILE:nillinker>
                        --runtime $<TARGET_FILE:nilruntime>
                        --interpreter $<TARGET_FILE:nilinterpreter>
            )
            set_tests_properties(ny.tools.native-fault-prefix PROPERTIES
                LABELS "tools;native;rc" SKIP_RETURN_CODE 77 TIMEOUT 120)
            add_test(
                NAME ny.tools.native-class-contract
                COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_class_contract.py"
                        --assembler $<TARGET_FILE:nilassembler>
                        --linker $<TARGET_FILE:nillinker>
                        --runtime $<TARGET_FILE:nilruntime>
                        --interpreter $<TARGET_FILE:nilinterpreter>
            )
            set_tests_properties(ny.tools.native-class-contract PROPERTIES
                LABELS "tools;native;rc" SKIP_RETURN_CODE 77 TIMEOUT 180)
            add_test(
                NAME ny.tools.native-object-pipeline
                COMMAND "${Python3_EXECUTABLE}"
                        "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_toolchain_pipeline.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --assembler $<TARGET_FILE:nilassembler>
                        --linker $<TARGET_FILE:nillinker>
                        --runtime $<TARGET_FILE:nilruntime>
                        --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/route_smoke.ny"
                        --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/route_smoke.stdout"
                        --work-dir "${CMAKE_CURRENT_BINARY_DIR}/tests/tools"
            )
            set_tests_properties(
                ny.tools.native-object-pipeline
                PROPERTIES
                    LABELS "tools;native;aot;security"
                    SKIP_RETURN_CODE 77
                    TIMEOUT 240
            )
        endif()

        add_test(
            NAME ny.interpreter.byte-io
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/interpreter/byte_io_roundtrip.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/byte-io.ny"
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
        )
        set_tests_properties(
            ny.interpreter.byte-io
            PROPERTIES LABELS "interpreter;io"
        )

        add_test(
            NAME ny.interpreter.secure-byte-io
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/interpreter/secure_byte_io.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/secure-byte-io.ny"
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
        )
        set_tests_properties(
            ny.interpreter.secure-byte-io
            PROPERTIES LABELS "interpreter;io;security"
        )

        add_test(
            NAME ny.interpreter.generic_enum_metadata
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/interpreter/generic_enum_metadata.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/generic_enum_metadata.ny"
                    --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/generic_enum_metadata.stdout"
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
        )
        set_tests_properties(
            ny.interpreter.generic_enum_metadata
            PROPERTIES LABELS "codegen;interpreter;nil"
        )

        set(NY_ROUTE_HARNESS
            "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/ny_route_matrix.py")

        function(add_ny_route_test test_name)
            add_test(
                NAME "${test_name}"
                COMMAND "${Python3_EXECUTABLE}" "${NY_ROUTE_HARNESS}"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --work-dir "${CMAKE_CURRENT_BINARY_DIR}/tests/routes"
                        --report-json "${CMAKE_CURRENT_BINARY_DIR}/tests/route-reports/${test_name}.json"
                        ${ARGN}
            )
            set_tests_properties(
                "${test_name}"
                PROPERTIES
                    LABELS "routes"
                    SKIP_RETURN_CODE 77
            )
        endfunction()

        foreach(nil_collection_fixture IN ITEMS array-capacity queue-ring hashmap-buckets-scalar record-arrays vector-fields)
            add_ny_route_test(
                ny.routes.${nil_collection_fixture}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_collection_fixture}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_collection_fixture}.stdout"
                --expected-exit 0 --routes all
                --compiler-arg=--sdk-path --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endforeach()
        add_ny_route_test(
            ny.routes.record-arrays-matrix
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/record-arrays-matrix.matrix"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/record-arrays-matrix.stdout"
            --expected-exit 0 --routes all
            --compiler-arg=--sdk-path --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        foreach(nil_aggregate_array_fixture IN ITEMS enum-arrays nested-arrays class-reference-arrays recursive-arrays)
            add_ny_route_test(
                ny.routes.${nil_aggregate_array_fixture}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_aggregate_array_fixture}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_aggregate_array_fixture}.stdout"
                --expected-exit 0 --routes all
                --compiler-arg=--sdk-path --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
            add_ny_route_test(
                ny.routes.${nil_aggregate_array_fixture}-matrix
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_aggregate_array_fixture}-matrix.matrix"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_aggregate_array_fixture}-matrix.stdout"
                --expected-exit 0 --routes all
                --compiler-arg=--sdk-path --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endforeach()
        foreach(nil_f32_fixture IN ITEMS scalar-f32-contract array-f32-contract)
            add_ny_route_test(
                ny.routes.${nil_f32_fixture}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_f32_fixture}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_f32_fixture}.stdout"
                --expected-exit 0 --routes all
                --compiler-arg=--sdk-path --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endforeach()
        add_ny_route_test(
            ny.routes.array-f32-contract-matrix
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/array-f32-contract-matrix.matrix"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/array-f32-contract-matrix.stdout"
            --expected-exit 0 --routes all
            --compiler-arg=--sdk-path --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_test(NAME ny.f32-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/f32_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>
                --assembler $<TARGET_FILE:nilassembler>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                --llvm "${NIL_ENABLE_LLVM}"
                --runtime-tests $<TARGET_FILE:ny_native_runtime_tests>
                --runtime-tests $<TARGET_FILE:nil_shared_runtime_tests>
        )
        set_tests_properties(ny.f32-contract PROPERTIES LABELS "native;arrays;scalar;nil" TIMEOUT 600)
        foreach(nil_array_contract IN ITEMS class_reference recursive)
            string(REPLACE "_" "-" nil_array_contract_name "${nil_array_contract}")
            add_test(
                NAME ny.${nil_array_contract_name}-array-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/${nil_array_contract}_array_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --assembler $<TARGET_FILE:nilassembler>
                        --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                        --llvm "${NIL_ENABLE_LLVM}"
                        --runtime-tests $<TARGET_FILE:ny_native_runtime_tests>
                        --runtime-tests $<TARGET_FILE:nil_shared_runtime_tests>
            )
            set_tests_properties(ny.${nil_array_contract_name}-array-contract PROPERTIES LABELS "native;arrays;nil" TIMEOUT 600)
        endforeach()
        add_test(
            NAME ny.enum-nested-array-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/enum_nested_array_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --assembler $<TARGET_FILE:nilassembler>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --llvm "${NIL_ENABLE_LLVM}"
                    --runtime-tests $<TARGET_FILE:ny_native_runtime_tests>
                    --runtime-tests $<TARGET_FILE:nil_shared_runtime_tests>
        )
        set_tests_properties(ny.enum-nested-array-contract PROPERTIES LABELS "native;arrays;nil" TIMEOUT 600)
        add_test(
            NAME ny.record-array-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_record_array_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --assembler $<TARGET_FILE:nilassembler>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --llvm "${NIL_ENABLE_LLVM}"
                    --runtime-tests $<TARGET_FILE:ny_native_runtime_tests>
                    --runtime-tests $<TARGET_FILE:nil_shared_runtime_tests>
        )
        set_tests_properties(ny.record-array-contract PROPERTIES LABELS "native;arrays;nil" TIMEOUT 600)
        add_ny_route_test(
            ny.routes.hashmap-buckets
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/hashmap-buckets.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/hashmap-buckets.stdout"
            --expected-exit 0 --routes all
            --compiler-arg=--sdk-path --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            matrix.routes.queue-ring
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/execution/queue-ring.matrix"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/execution/queue-ring.expected"
            --expected-exit 0 --routes all
            --compiler-arg=--sdk-path --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        foreach(nil_assignment_frontend IN ITEMS ny matrix)
            if(nil_assignment_frontend STREQUAL "matrix")
                set(nil_assignment_fixture definite-assignment-matrix)
            else()
                set(nil_assignment_fixture definite-assignment)
            endif()
            add_ny_route_test(
                ny.routes.${nil_assignment_fixture}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_assignment_fixture}.${nil_assignment_frontend}"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_assignment_fixture}.stdout"
                --expected-exit 0 --routes all
            )
        endforeach()
        add_test(NAME tools.definite-assignment
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/definite_assignment_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>
                --assembler $<TARGET_FILE:nilassembler>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(tools.definite-assignment PROPERTIES LABELS "compiler;tools" TIMEOUT 300)
        add_ny_route_test(
            matrix.routes.lexical-name-scopes
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/routes/lexical-name-scopes.matrix"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/routes/lexical-name-scopes.stdout"
            --expected-exit 0 --routes all
            --compiler-arg=--sdk-path --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )

        # Matrix stage 6: faults, ownership, parallelism, time and assembly on
        # the execution routes. The samples are the normative corpus, so the
        # route tests run the samples themselves rather than copies.
        foreach(matrix_stage6_sample IN ITEMS 08-faults 09-memory 10-concurrency-and-time 13-context-and-interop)
            add_ny_route_test(
                matrix.routes.${matrix_stage6_sample}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/matrix/samples/${matrix_stage6_sample}.matrix"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/routes/${matrix_stage6_sample}.stdout"
                --expected-exit 0
                --routes all
            )
        endforeach()
        # Inline assembly is a native-only operation. The interpreted routes
        # must REJECT a program that reaches it with a diagnostic naming the
        # route, never emulate it; the native routes execute the same page.
        add_ny_route_test(
            matrix.routes.inline-assembly-interpreted
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/routes/inline-assembly-host.matrix"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/routes/inline-assembly-interpreted.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter,bundle-text,bundle-binary
        )
        add_ny_route_test(
            matrix.routes.inline-assembly-native
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/routes/inline-assembly-host.matrix"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/routes/inline-assembly-native.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
        )

        add_ny_route_test(
            ny.routes.native-string-escape-parity
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-string-escape-parity.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-string-escape-parity.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.lexical-global-shadow
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/lexical-global-shadow.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/lexical-global-shadow.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.lexical-storage
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/lexical-storage.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/lexical-storage.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.lexical-aggregate-storage
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/lexical-aggregate-storage.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/lexical-aggregate-storage.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.call-return-contract
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/call-return-contract.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/call-return-contract.stdout"
            --expected-exit 0
            --routes all
        )
        foreach(ny_rc_fixture IN ITEMS native-expression-joins user-function-dispatch scalar-cast-contract scalar-arithmetic-contract scalar-array-handle-collision assignment-contract trait-contract trait-associated match-literal-contract cast-identity-contract native-time-contract native-nested-reference scalar-array-parity native-global-contract native-scalar-fields module-global-contract class-execution fault-control-flow fault-nominal-identity)
            add_ny_route_test(
                ny.routes.${ny_rc_fixture}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_rc_fixture}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_rc_fixture}.stdout"
                --expected-exit 0
                --routes all
            )
        endforeach()
        add_ny_route_test(
            ny.routes.stl-array-primitives
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/stl-array-primitives.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/stl-array-primitives.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        foreach(ny_checked_fixture IN ITEMS checked-hex-runtime checked-binary-runtime checked-varint-runtime checked-crc-runtime checked-array-runtime stable-index-ordering numeric-value-ordering text-value-ordering text-whitespace-escapes stdlib-native-primitives database-sqlite-runtime reflection-values standard-namespace-aliases)
            add_ny_route_test(
                ny.routes.${ny_checked_fixture}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_checked_fixture}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_checked_fixture}.stdout"
                --expected-exit 0
                --routes all
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endforeach()
        foreach(gguf_fixture IN ITEMS gguf-metadata.ny gguf-metadata-matrix.matrix)
            get_filename_component(gguf_test_name "${gguf_fixture}" NAME_WE)
            add_ny_route_test(
                ny.routes.${gguf_test_name}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${gguf_fixture}"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${gguf_test_name}.stdout"
                --expected-exit 0
                --routes text-interpreter,binary-interpreter,bundle-text,bundle-binary
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endforeach()
        add_ny_route_test(
            ny.routes.reflection-values-matrix
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reflection-values-matrix.matrix"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reflection-values-matrix.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_test(NAME nil.native-argument-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_argument_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>
                --interpreter $<TARGET_FILE:nilinterpreter>
                --assembler $<TARGET_FILE:nilassembler>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.native-argument-contract PROPERTIES LABELS "interop;routes" TIMEOUT 180)
        if(NIL_ENABLE_LLVM)
            add_test(NAME nil.native-console-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_console_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --assembler $<TARGET_FILE:nilassembler>
                    --linker $<TARGET_FILE:nillinker>
                    --runtime $<TARGET_FILE:nilruntime>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src")
            set_tests_properties(nil.native-console-contract PROPERTIES LABELS "console;native;routes" TIMEOUT 180)
        endif()
        if(TARGET aperture)
            add_executable(nil_vm_memory_profile_tests tests/vm_memory_profile_tests.cpp)
            target_link_libraries(nil_vm_memory_profile_tests PRIVATE nilcompiler_core)
            target_compile_features(nil_vm_memory_profile_tests PRIVATE cxx_std_17)
            foreach(profile_mode IN ITEMS restart failure stepping abandoned)
                add_test(NAME aperture.vm-profile-${profile_mode}
                    COMMAND $<TARGET_FILE:nil_vm_memory_profile_tests> ${profile_mode})
                set_tests_properties(aperture.vm-profile-${profile_mode}
                    PROPERTIES LABELS "aperture;memory;interpreter" TIMEOUT 30)
            endforeach()
            add_executable(nil_memory_profile_probe tests/tools/memory_profile_probe.cpp nilcompiler/src/memory_profile.cpp)
            target_include_directories(nil_memory_profile_probe PRIVATE nilcompiler/src)
            target_compile_features(nil_memory_profile_probe PRIVATE cxx_std_17)
            target_link_libraries(nil_memory_profile_probe PRIVATE Threads::Threads)
            add_test(NAME aperture.memory-collector-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/memory_profile_contract.py"
                    --probe $<TARGET_FILE:nil_memory_profile_probe>)
            set_tests_properties(aperture.memory-collector-contract PROPERTIES LABELS "aperture;memory" TIMEOUT 30)
            add_test(NAME aperture.memory-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/aperture_memory_contract.py"
                    --aperture $<TARGET_FILE:aperture>
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --llvm "${NIL_ENABLE_LLVM}")
            set_tests_properties(aperture.memory-contract PROPERTIES LABELS "aperture;memory;routes" TIMEOUT 180)
        endif()
        add_test(
            NAME nil.analysis
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/analysis_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
        )
        set_tests_properties(nil.analysis PROPERTIES LABELS "analysis;typecheck" TIMEOUT 90)
        add_executable(ny_source_span_tests tests/source_span_tests.cpp)
        target_link_libraries(ny_source_span_tests PRIVATE nilcompiler_core)
        target_compile_features(ny_source_span_tests PRIVATE cxx_std_17)
        add_test(NAME parser.source-spans COMMAND ny_source_span_tests)
        add_executable(nil_matrix_source_spans tests/matrix_source_spans.cpp)
        target_link_libraries(nil_matrix_source_spans PRIVATE nilcompiler_core)
        target_compile_features(nil_matrix_source_spans PRIVATE cxx_std_17)
        add_test(NAME parser.matrix-source-spans COMMAND nil_matrix_source_spans)
        add_test(NAME nil.semantic-index
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/semantic_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        add_test(NAME nil.completion
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/completion_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(nil.completion PROPERTIES LABELS "analysis;semantic" TIMEOUT 90)
        add_test(NAME nil.member-completion
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/member_completion_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(nil.member-completion PROPERTIES LABELS "analysis;semantic" TIMEOUT 120)
        add_test(NAME nil.signature
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/signature_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(nil.signature PROPERTIES LABELS "analysis;semantic" TIMEOUT 90)
        add_test(NAME nil.module-context
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/module_context_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.module-context PROPERTIES LABELS "analysis;typecheck;routes" TIMEOUT 120)
        add_test(NAME nil.module-alias
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/module_alias_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.module-alias PROPERTIES LABELS "analysis;typecheck;routes" TIMEOUT 180)
        add_test(NAME nil.imported-functions
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/imported_function_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.imported-functions PROPERTIES LABELS "analysis;typecheck;routes" TIMEOUT 180)
        add_test(NAME nil.matrix-constructor-lookup
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/matrix_constructor_lookup.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.matrix-constructor-lookup PROPERTIES LABELS "matrix;analysis;typecheck;routes" TIMEOUT 180)
        add_test(NAME nil.bundle-entry
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/bundle_entry_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --builder $<TARGET_FILE:nilbuild>)
        set_tests_properties(nil.bundle-entry PROPERTIES LABELS "tools;project;routes" TIMEOUT 120)
        if(APPLE)
            # Both languages exercise fresh, rejected and cached project
            # builds. Retain the separate 45s deadline on each command.
            set_tests_properties(nil.bundle-entry PROPERTIES TIMEOUT 360)
        endif()
        add_test(NAME nil.source-target
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/source_target_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --builder $<TARGET_FILE:nilbuild> --tester $<TARGET_FILE:niltest>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.source-target PROPERTIES LABELS "analysis;parser;project;routes" TIMEOUT 180)
        add_test(NAME nil.public-exports
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/public_exports_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.public-exports PROPERTIES LABELS "analysis;typecheck;routes" TIMEOUT 180)
        set_tests_properties(parser.source-spans parser.matrix-source-spans nil.semantic-index
            PROPERTIES LABELS "analysis;semantic" TIMEOUT 60)
        add_test(NAME matrix.function-values
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/function_value_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>)
        set_tests_properties(matrix.function-values PROPERTIES LABELS "matrix;analysis;interpreter" TIMEOUT 60)
        add_test(NAME matrix.named-arguments
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/named_argument_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(matrix.named-arguments PROPERTIES LABELS "matrix;analysis;routes" TIMEOUT 120)
        add_test(NAME matrix.parameters
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/parameter_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(matrix.parameters PROPERTIES LABELS "matrix;analysis;routes;references" TIMEOUT 240)
        add_test(NAME nil.reflection-consumer
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/reflection_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.reflection-consumer PROPERTIES LABELS "analysis;reflection;routes" TIMEOUT 120)
        if(NIL_ENABLE_QR_PNG)
            add_test(NAME nil.qr-png
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/qr_png_contract.py"
                        --compiler $<TARGET_FILE:nilcompiler>
                        --interpreter $<TARGET_FILE:nilinterpreter>
                        --root "${CMAKE_CURRENT_SOURCE_DIR}")
            set_tests_properties(nil.qr-png PROPERTIES LABELS "image;interpreter" TIMEOUT 50)
        endif()
        add_test(NAME nil.text-excerpt
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/text_excerpt_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --root "${CMAKE_CURRENT_SOURCE_DIR}")
        set_tests_properties(nil.text-excerpt PROPERTIES LABELS "text;interpreter" TIMEOUT 60)
        if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
            add_test(NAME nil.calendar-conversion
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/calendar_conversion_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src")
            set_tests_properties(nil.calendar-conversion PROPERTIES LABELS "calendar;interpreter" TIMEOUT 60)
        endif()
        add_test(NAME nil.runtime-provider-environment
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_runtime_provider_environment.py")
        set_tests_properties(nil.runtime-provider-environment PROPERTIES LABELS "database;tools;routes" TIMEOUT 30)
        add_test(NAME nil.database-readonly
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/database_readonly.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src")
        set_tests_properties(nil.database-readonly PROPERTIES LABELS "database;matrix;routes" SKIP_RETURN_CODE 77 TIMEOUT 90)
        add_test(NAME nil.database-postgresql-fixture
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/test_database_postgresql_isolated.py")
        set_tests_properties(nil.database-postgresql-fixture PROPERTIES LABELS "database;tools" TIMEOUT 30)
        set(NIL_POSTGRESQL_ROUTE_REQUIREMENTS)
        if(NIL_ENABLE_LLVM)
            list(APPEND NIL_POSTGRESQL_ROUTE_REQUIREMENTS --require-all-routes)
        endif()
        add_test(NAME nil.database-postgresql
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/database_postgresql_isolated.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                --provider-test $<TARGET_FILE:ny_database_runtime_tests>
                --report-dir "${CMAKE_CURRENT_BINARY_DIR}/tests/database-postgresql"
                ${NIL_POSTGRESQL_ROUTE_REQUIREMENTS})
        set_tests_properties(nil.database-postgresql PROPERTIES LABELS "database;routes" SKIP_RETURN_CODE 77 TIMEOUT 360)
        if(TARGET nilassembler AND NIL_ENABLE_LLVM)
            add_test(NAME nil.database-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/database_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler> --assembler $<TARGET_FILE:nilassembler>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src")
            set_tests_properties(nil.database-contract PROPERTIES LABELS "database;native" SKIP_RETURN_CODE 77 TIMEOUT 120)
        endif()

        add_ny_route_test(
            ny.routes.async-hostname-resolution
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/async-hostname-resolution.matrix"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/async-hostname-resolution.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )

        add_ny_route_test(
            ny.routes.pcm-wav
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/pcm-wav.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/pcm-wav.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )

        if(NIL_ENABLE_ICU_IDNA)
            add_ny_route_test(
                matrix.routes.net-idna
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/io/net-idna.matrix"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/io/net-idna.stdout"
                --expected-exit 0
                --routes text-interpreter,binary-interpreter
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endif()

        if(NIL_ENABLE_OPENSSL_TLS)
            add_ny_route_test(
                matrix.routes.ed25519
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/ed25519-fixture.matrix"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/ed25519-fixture.stdout"
                --expected-exit 0
                --routes text-interpreter,binary-interpreter
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endif()

        add_ny_route_test(
            ny.routes.dbus-wire
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/dbus-wire.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/dbus-wire.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )

        add_ny_route_test(
            ny.routes.packed-byte-xor
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/packed-byte-xor.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/packed-byte-xor.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )

        add_ny_route_test(
            ny.routes.checked-array-matrix-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/checked-array-matrix-runtime.matrix"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/checked-array-matrix-runtime.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.stable-index-ordering-matrix
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/stable-index-ordering-matrix.matrix"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/stable-index-ordering-matrix.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.numeric-value-ordering-matrix
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/numeric-value-ordering-matrix.matrix"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/numeric-value-ordering-matrix.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.text-value-ordering-matrix
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/text-value-ordering-matrix.matrix"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/text-value-ordering-matrix.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.text-whitespace-escapes-matrix
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/text-whitespace-escapes-matrix.matrix"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/text-whitespace-escapes-matrix.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        foreach(ny_primitive_fixture IN ITEMS stdlib-native-primitives-shadow stdlib-native-primitives-lifetime)
            add_ny_route_test(
                ny.routes.${ny_primitive_fixture}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_primitive_fixture}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_primitive_fixture}.stdout"
                --expected-exit 0
                --routes all
            )
        endforeach()
        # Native text currently rejects embedded NUL at source compilation.
        # This fixture tests strict decoding of that input on the four routes
        # that can represent it; it is not a native text compatibility claim.
        add_ny_route_test(
            ny.routes.checked-hex-nul-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/checked-hex-nul-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/checked-hex-nul-runtime.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter,bundle-text,bundle-binary
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        foreach(ny_checked_reject IN ITEMS checked-hex-reject checked-hex-odd-reject stdlib-native-primitives-panic)
            set(ny_checked_stderr "${ny_checked_reject}.stderr")
            if(ny_checked_reject STREQUAL "checked-hex-odd-reject")
                set(ny_checked_stderr "core-convert-odd-hex-reject.stderr")
            endif()
            add_ny_route_test(
                ny.routes.${ny_checked_reject}-interpreter
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_checked_reject}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
                --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_checked_stderr}"
                --expected-exit 1
                --routes text-interpreter,binary-interpreter,bundle-text,bundle-binary
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
            add_ny_route_test(
                ny.routes.${ny_checked_reject}-native
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_checked_reject}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
                --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_checked_reject}.native.stderr"
                --expected-exit 1
                --routes llvm-jit,llvm-aot
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endforeach()
        add_ny_route_test(
            ny.routes.native-managed-lifetime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-managed-lifetime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-managed-lifetime.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.fault-managed-lifetime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/fault-managed-lifetime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/fault-managed-lifetime.stdout"
            --expected-exit 0
            --routes all
            --timeout 30
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.class-polymorphism
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/class-polymorphism.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/class-polymorphism.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.class-polymorphism-unmanaged
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/class-polymorphism.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/class-polymorphism.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--unmanaged
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.reference-handles
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reference-handles.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reference-handles.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.parallel-map
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/parallel-map.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/parallel-map.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.owned-buffers
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/owned-buffers.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/owned-buffers.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.owned-buffers-unmanaged
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/owned-buffers.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/owned-buffers.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--unmanaged
        )
        add_ny_route_test(
            ny.routes.fault-uncaught
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/fault-uncaught.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/fault-uncaught.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/fault-uncaught.stderr"
            --expected-exit 1
            --routes all
        )
        foreach(ny_fault_fixture IN ITEMS fault-control-flow fault-nominal-identity fault-managed-lifetime)
            add_ny_route_test(
                ny.routes.${ny_fault_fixture}-unmanaged
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_fault_fixture}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_fault_fixture}.stdout"
                --expected-exit 0
                --routes llvm-jit,llvm-aot
                --compiler-arg=--unmanaged
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endforeach()
        add_ny_route_test(
            ny.routes.fault-global-initializer
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/fault-global-initializer.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/fault-global-initializer.stderr"
            --expected-exit 1
            --routes all
        )
        add_ny_route_test(
            ny.routes.fault-fatal-trap
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/fault-fatal-trap.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/runtime_error.stderr"
            --expected-exit 1
            --routes all
        )
        add_ny_route_test(
            ny.routes.stl-array-negative-size-interpreter
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/stl-array-negative-size.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/stl-array-negative-size.runtime.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter,bundle-text,bundle-binary
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.stl-array-negative-size-native
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/stl-array-negative-size.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/stl-array-negative-size.native.stderr"
            --expected-exit 1
            --routes llvm-jit,llvm-aot
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        foreach(ny_native_fixture IN ITEMS native-nested-reference scalar-array-parity)
            add_ny_route_test(
                ny.routes.${ny_native_fixture}-unmanaged
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_native_fixture}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_native_fixture}.stdout"
                --expected-exit 0
                --routes llvm-jit,llvm-aot
                --compiler-arg=--unmanaged
            )
        endforeach()
        foreach(ny_cast_reject IN ITEMS positive-overflow negative-overflow nan infinity)
            add_ny_route_test(
                ny.routes.scalar-cast-${ny_cast_reject}-interpreter
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/scalar-cast-${ny_cast_reject}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
                --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/scalar-cast-range.runtime.stderr"
                --expected-exit 1
                --routes text-interpreter,binary-interpreter,bundle-text,bundle-binary
            )
            add_ny_route_test(
                ny.routes.scalar-cast-${ny_cast_reject}-native
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/scalar-cast-${ny_cast_reject}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
                --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/scalar-cast-range.native.stderr"
                --expected-exit 1
                --routes llvm-jit,llvm-aot
            )
        endforeach()
        add_ny_route_test(
            ny.routes.scalar-cast-u64
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/scalar-cast-u64.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/scalar-cast-u64.stdout"
            --expected-exit 0
            --routes all
        )
        foreach(ny_cast_width IN ITEMS i8 i16)
            add_ny_route_test(
                ny.routes.scalar-cast-unsupported-${ny_cast_width}
                --compiler-arg=--no-typecheck
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/scalar-cast-unsupported-${ny_cast_width}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
                --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/scalar-cast-unsupported-${ny_cast_width}.runtime.stderr"
                --expected-exit 1
                --routes text-interpreter,binary-interpreter,bundle-text,bundle-binary
            )
        endforeach()
        add_ny_route_test(
            ny.routes.smoke
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/route_smoke.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/route_smoke.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.exit-code
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/return_seven.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/return_seven.stdout"
            --expected-exit 7
            --routes all
        )
        add_ny_route_test(
            ny.routes.globals
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/globals.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/globals.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.floating-comparisons
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/floating-comparisons.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/floating-comparisons.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.floating-array-values
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/floating-array-values.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/floating-array-values.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.integer-array-values
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/integer-array-values.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/integer-array-values.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.numeric-literals
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/numeric-literals.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/numeric-literals.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.generic-impl-method
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/generic-impl-method.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/generic-impl-method.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.impl-generic-bound-member
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/impl-generic-bound-member.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/impl-generic-bound-member.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.generic-multiple-trait-impls
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/generic-multiple-trait-impls.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/generic-multiple-trait-impls.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.method-named-main
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/method-named-main.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/method-named-main.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.intrinsic-wrapper-parameters
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/intrinsic-wrapper-parameters.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/intrinsic-wrapper-parameters.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.native-math-intrinsic-module
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-math-intrinsic-module.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-math-intrinsic-module.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.logical-bitwise
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/logical-bitwise.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/logical-bitwise.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.native_text_concat
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-unsupported-string-concat.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-unsupported-string-concat.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.native_text_content_comparison
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-unsupported-text-comparison.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-unsupported-text-comparison.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.text-comparison-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/text-comparison-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/text-comparison-runtime.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.native-typed-text-abi
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-unsupported-text-abi.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-unsupported-text-abi.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.native-typed-text-return
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-unsupported-text-return.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-unsupported-text-return.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.native-handle-abi
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-handle-abi.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-handle-abi.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.native-builtin-pointer-metadata
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-builtin-pointer-metadata.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-builtin-pointer-metadata.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
        )
        add_ny_route_test(
            ny.routes.native-pointer-ownership-families
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-pointer-ownership-families.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-pointer-ownership-families.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
        )
        add_ny_route_test(
            ny.routes.native-pointer-tombstone
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-pointer-tombstone.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-pointer-tombstone.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
        )
        add_ny_route_test(
            ny.routes.native-rejects-reserved-runtime-symbol
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-reserved-runtime-symbol.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --xfail "llvm-jit=reachable Ny definitions cannot replace native runtime ABI symbols"
            --xfail "llvm-aot=reachable Ny definitions cannot replace native runtime ABI symbols"
            --xfail-stderr-contains "llvm-jit=reachable function name 'nyrt_alloc' is reserved by the native runtime ABI"
            --xfail-stderr-contains "llvm-aot=reachable function name 'nyrt_alloc' is reserved by the native runtime ABI"
        )
        add_ny_route_test(
            ny.routes.native-runtime-symbol-isolation
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-runtime-symbol-isolation.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-runtime-symbol-isolation.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.native-rejects-mul-handle
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-numeric-mul-handle.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM numeric multiplication requires scalar operands"
            --xfail "llvm-aot=LLVM numeric multiplication requires scalar operands"
            --xfail-stderr-contains "llvm-jit=MUL operands must be numeric scalars"
            --xfail-stderr-contains "llvm-aot=MUL operands must be numeric scalars"
        )
        add_ny_route_test(
            ny.routes.native-rejects-neg-handle
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-numeric-neg-handle.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM numeric negation requires a scalar operand"
            --xfail "llvm-aot=LLVM numeric negation requires a scalar operand"
            --xfail-stderr-contains "llvm-jit=NEG operand must be a numeric scalar"
            --xfail-stderr-contains "llvm-aot=NEG operand must be a numeric scalar"
        )
        add_ny_route_test(
            ny.routes.native-rejects-enum-multiply
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-numeric-enum-mul.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM enum metadata is not numeric"
            --xfail "llvm-aot=LLVM enum metadata is not numeric"
            --xfail-stderr-contains "llvm-jit=MUL operands must be numeric scalars"
            --xfail-stderr-contains "llvm-aot=MUL operands must be numeric scalars"
        )
        add_ny_route_test(
            ny.routes.native-rejects-enum-comparison
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-enum-comparison.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM enum comparison must match interpreter rejection"
            --xfail "llvm-aot=LLVM enum comparison must match interpreter rejection"
            --xfail-stderr-contains "llvm-jit=enum-valued comparisons are not implemented for CMP_EQ"
            --xfail-stderr-contains "llvm-aot=enum-valued comparisons are not implemented for CMP_EQ"
        )
        add_ny_route_test(
            ny.routes.native-rejects-free-text
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-builtin-free-text.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM free requires owned raw-pointer metadata"
            --xfail "llvm-aot=LLVM free requires owned raw-pointer metadata"
            --xfail-stderr-contains "llvm-jit=builtin 'free' requires exact raw-pointer metadata ptr<i32>, ptr<i64>, ptr<bool>, or ptr<u8>"
            --xfail-stderr-contains "llvm-aot=builtin 'free' requires exact raw-pointer metadata ptr<i32>, ptr<i64>, ptr<bool>, or ptr<u8>"
        )
        add_ny_route_test(
            ny.routes.native-rejects-free-array
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-builtin-free-array.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM free rejects managed array handles"
            --xfail "llvm-aot=LLVM free rejects managed array handles"
            --xfail-stderr-contains "llvm-jit=builtin 'free' requires exact raw-pointer metadata ptr<i32>, ptr<i64>, ptr<bool>, or ptr<u8>"
            --xfail-stderr-contains "llvm-aot=builtin 'free' requires exact raw-pointer metadata ptr<i32>, ptr<i64>, ptr<bool>, or ptr<u8>"
        )
        add_ny_route_test(
            ny.routes.native-rejects-read-i32-text
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-builtin-read-text.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM read_i32 requires ptr<i32> metadata"
            --xfail "llvm-aot=LLVM read_i32 requires ptr<i32> metadata"
            --xfail-stderr-contains "llvm-jit=builtin 'read_i32' requires exact raw-pointer metadata ptr<i32>"
            --xfail-stderr-contains "llvm-aot=builtin 'read_i32' requires exact raw-pointer metadata ptr<i32>"
        )
        add_ny_route_test(
            ny.routes.native-rejects-read-i32-pointer-kind
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-builtin-read-wrong-pointer.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM read_i32 rejects other raw-pointer element metadata"
            --xfail "llvm-aot=LLVM read_i32 rejects other raw-pointer element metadata"
            --xfail-stderr-contains "llvm-jit=builtin 'read_i32' requires exact raw-pointer metadata ptr<i32>"
            --xfail-stderr-contains "llvm-aot=builtin 'read_i32' requires exact raw-pointer metadata ptr<i32>"
        )
        add_ny_route_test(
            ny.routes.native-rejects-write-i32-text
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-builtin-write-text.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM write_i32 requires ptr<i32> metadata"
            --xfail "llvm-aot=LLVM write_i32 requires ptr<i32> metadata"
            --xfail-stderr-contains "llvm-jit=builtin 'write_i32' requires exact raw-pointer metadata ptr<i32>"
            --xfail-stderr-contains "llvm-aot=builtin 'write_i32' requires exact raw-pointer metadata ptr<i32>"
        )
        add_ny_route_test(
            ny.routes.native-rejects-write-i32-struct
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-builtin-write-struct.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM write_i32 rejects aggregate handles"
            --xfail "llvm-aot=LLVM write_i32 rejects aggregate handles"
            --xfail-stderr-contains "llvm-jit=builtin 'write_i32' requires exact raw-pointer metadata ptr<i32>"
            --xfail-stderr-contains "llvm-aot=builtin 'write_i32' requires exact raw-pointer metadata ptr<i32>"
        )
        add_ny_route_test(
            ny.routes.native-struct-abi
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-struct-abi.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-struct-abi.stdout"
            --expected-exit 0
            --routes all
        )
        foreach(nil_choice_fixture IN ITEMS choice-text-fields choice-text-fields-matrix)
            if(nil_choice_fixture MATCHES "-matrix$")
                set(nil_choice_suffix matrix)
            else()
                set(nil_choice_suffix ny)
            endif()
            add_ny_route_test(
                ny.routes.${nil_choice_fixture}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_choice_fixture}.${nil_choice_suffix}"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_choice_fixture}.stdout"
                --expected-exit 0
                --routes all
                --with-stdlib
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endforeach()
        add_ny_route_test(
            ny.routes.native-exhaustive-result-return
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-exhaustive-result-return.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-exhaustive-result-return.stdout"
            --expected-exit 0
            --routes all
            --with-stdlib
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        # Extension methods on builtin types. A method's symbol is built from
        # the impl target while the call site builds it from the receiver's
        # inferred type; module-qualifying a builtin target made the two
        # disagree and every such call failed with an unknown function.
        add_ny_route_test(
            ny.routes.primitive-extension
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/primitive-extension.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/primitive-extension.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter,bundle-text,bundle-binary
        )
        add_ny_route_test(
            ny.routes.nonvoid-fallthrough-interpreter
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/nonvoid-fallthrough.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/nonvoid-fallthrough-interpreter.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter,bundle-text,bundle-binary
        )
        add_ny_route_test(
            ny.routes.nonvoid-fallthrough-native
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/nonvoid-fallthrough.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/nonvoid-fallthrough-native.stderr"
            --expected-exit 1
            --routes llvm-jit,llvm-aot
        )
        add_ny_route_test(
            ny.routes.native-rejects-struct-signature-mismatch
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-struct-signature-mismatch.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM must reject mismatched struct signatures"
            --xfail "llvm-aot=LLVM must reject mismatched struct signatures"
            --xfail-stderr-contains "llvm-jit=passes 'left_record' to aggregate parameter"
            --xfail-stderr-contains "llvm-aot=passes 'left_record' to aggregate parameter"
        )
        add_ny_route_test(
            ny.routes.native-rejects-struct-field-mismatch
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-struct-field-mismatch.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM must reject mismatched typed struct fields"
            --xfail "llvm-aot=LLVM must reject mismatched typed struct fields"
            --xfail-stderr-contains "llvm-jit=expects native handle type 'ptr<i64>', got 'ptr<i32>'"
            --xfail-stderr-contains "llvm-aot=expects native handle type 'ptr<i64>', got 'ptr<i32>'"
        )
        add_ny_route_test(
            ny.routes.native-struct-text-array-field
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-struct-text-array-field.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.native-rejects-fabricated-recursive-value
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-struct-recursive-field.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=cannot fabricate an aggregate from a scalar"
            --xfail "llvm-aot=cannot fabricate an aggregate from a scalar"
            --xfail-stderr-contains "llvm-jit=requires aggregate type"
            --xfail-stderr-contains "llvm-aot=requires aggregate type"
        )
        add_ny_route_test(
            ny.routes.rejects-incomplete-struct-literal
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-struct-incomplete.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-struct-incomplete.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.rejects-invalid-struct-literal-fields
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-struct-literal-fields.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-struct-literal-fields.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.native-rejects-incomplete-struct-literal
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-struct-incomplete.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM must reject native structs with uninitialized fields"
            --xfail "llvm-aot=LLVM must reject native structs with uninitialized fields"
            --xfail-stderr-contains "llvm-jit=leaves required field 'label' uninitialized"
            --xfail-stderr-contains "llvm-aot=leaves required field 'label' uninitialized"
        )
        add_ny_route_test(
            ny.routes.native-rejects-generic-enum-signature
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-generic-enum-signature.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=an integer cannot satisfy a concrete generic enum parameter"
            --xfail "llvm-aot=an integer cannot satisfy a concrete generic enum parameter"
            --xfail-stderr-contains "llvm-jit=passes 'i64' to enum parameter 'value' of type 'generic_mode<i32>'"
            --xfail-stderr-contains "llvm-aot=passes 'i64' to enum parameter 'value' of type 'generic_mode<i32>'"
        )
        add_ny_route_test(
            ny.routes.native_generic_enum_construction
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-generic-enum-construction.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-generic-enum-construction.stdout"
            --expected-exit 0
            --routes all
        )
        foreach(nil_enum_language IN ITEMS ny matrix)
            add_ny_route_test(
                nil.routes.enum-assignment-context-${nil_enum_language}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/enum-assignment-context.${nil_enum_language}"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/enum-assignment-context.stdout"
                --expected-exit 0 --routes all
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src)
        endforeach()
        add_ny_route_test(
            ny.routes.native-rejects-unknown-nominal-signature
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-unknown-nominal-signature.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=unknown nominal signatures cannot use the scalar word ABI"
            --xfail "llvm-aot=unknown nominal signatures cannot use the scalar word ABI"
            --xfail-stderr-contains "llvm-jit=has no exact native ABI metadata"
            --xfail-stderr-contains "llvm-aot=has no exact native ABI metadata"
        )
        add_ny_route_test(
            ny.routes.native-rejects-handle-signature-mismatch
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-handle-signature-mismatch.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM must reject mismatched opaque handle signatures"
            --xfail "llvm-aot=LLVM must reject mismatched opaque handle signatures"
            --xfail-stderr-contains "llvm-jit=passes 'ptr<i32>' to handle parameter"
            --xfail-stderr-contains "llvm-aot=passes 'ptr<i32>' to handle parameter"
        )
        add_ny_route_test(
            ny.routes.native-rejects-array-signature-mismatch
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-array-signature-mismatch.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM must reject mismatched array handle signatures"
            --xfail "llvm-aot=LLVM must reject mismatched array handle signatures"
            --xfail-stderr-contains "llvm-jit=passes 'array<i32>' to handle parameter"
            --xfail-stderr-contains "llvm-aot=passes 'array<i32>' to handle parameter"
        )
        add_ny_route_test(
            ny.routes.native-rejects-cast-laundering
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-cast-laundering.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=ordinary CAST cannot launder a typed handle through an integer"
            --xfail "llvm-aot=ordinary CAST cannot launder a typed handle through an integer"
            --xfail-stderr-contains "llvm-jit=ordinary CAST cannot convert native handle 'ptr<i32>' to scalar type 'i64'"
            --xfail-stderr-contains "llvm-aot=ordinary CAST cannot convert native handle 'ptr<i32>' to scalar type 'i64'"
        )
        add_ny_route_test(
            ny.routes.native-rejects-integer-to-handle-cast
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-integer-to-handle-cast.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=ordinary CAST cannot manufacture a typed handle from an integer"
            --xfail "llvm-aot=ordinary CAST cannot manufacture a typed handle from an integer"
            --xfail-stderr-contains "llvm-jit=to native handle type 'ptr<i32>'"
            --xfail-stderr-contains "llvm-aot=to native handle type 'ptr<i32>'"
        )
        add_ny_route_test(
            ny.routes.native-rejects-integer-enum-parameter
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-enum-integer-parameter.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=enum parameters require exact enum metadata"
            --xfail "llvm-aot=enum parameters require exact enum metadata"
            --xfail-stderr-contains "llvm-jit=passes 'i64' to enum parameter 'value' of type 'native_mode'"
            --xfail-stderr-contains "llvm-aot=passes 'i64' to enum parameter 'value' of type 'native_mode'"
        )
        add_ny_route_test(
            ny.routes.native-rejects-enum-parameter-mismatch
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-enum-parameter-mismatch.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=distinct enum schemas cannot cross a call boundary"
            --xfail "llvm-aot=distinct enum schemas cannot cross a call boundary"
            --xfail-stderr-contains "llvm-jit=passes 'source_mode' to enum parameter 'value' of type 'target_mode'"
            --xfail-stderr-contains "llvm-aot=passes 'source_mode' to enum parameter 'value' of type 'target_mode'"
        )
        add_ny_route_test(
            ny.routes.native-rejects-enum-return-mismatch
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-enum-return-mismatch.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=distinct enum schemas cannot cross a return boundary"
            --xfail "llvm-aot=distinct enum schemas cannot cross a return boundary"
            --xfail-stderr-contains "llvm-jit=returns 'source_mode' where its NIL signature requires enum type 'target_mode'"
            --xfail-stderr-contains "llvm-aot=returns 'source_mode' where its NIL signature requires enum type 'target_mode'"
        )
        add_ny_route_test(
            ny.routes.native-rejects-integer-enum-return
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-enum-integer-return.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=enum returns require exact enum metadata"
            --xfail "llvm-aot=enum returns require exact enum metadata"
            --xfail-stderr-contains "llvm-jit=returns 'i64' where its NIL signature requires enum type 'native_mode'"
            --xfail-stderr-contains "llvm-aot=returns 'i64' where its NIL signature requires enum type 'native_mode'"
        )
        add_ny_route_test(
            ny.routes.native-rejects-direct-array-literal-mismatch
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-array-direct-literal-mismatch.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=array literals retain their concrete element ABI"
            --xfail "llvm-aot=array literals retain their concrete element ABI"
            --xfail-stderr-contains "llvm-jit=passes 'array<i32>' to handle parameter 'values' of type 'array<i64>'"
            --xfail-stderr-contains "llvm-aot=passes 'array<i32>' to handle parameter 'values' of type 'array<i64>'"
        )
        add_ny_route_test(
            ny.routes.native-rejects-struct-array-literal-mismatch
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-struct-array-literal-mismatch.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=array constructor fields retain their concrete element ABI"
            --xfail "llvm-aot=array constructor fields retain their concrete element ABI"
            --xfail-stderr-contains "llvm-jit=SET_FIELD 'values' in function 'main' expects native handle type 'array<i64>', got 'array<i32>'"
            --xfail-stderr-contains "llvm-aot=SET_FIELD 'values' in function 'main' expects native handle type 'array<i64>', got 'array<i32>'"
        )
        add_ny_route_test(
            ny.routes.native-rejects-untyped-array-literal
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-array-untyped-literal.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM cannot lower wildcard array element layouts"
            --xfail "llvm-aot=LLVM cannot lower wildcard array element layouts"
            --xfail-stderr-contains "llvm-jit=requires exact contextual element metadata"
            --xfail-stderr-contains "llvm-aot=requires exact contextual element metadata"
        )
        add_ny_route_test(
            ny.routes.native-rejects-uncontextual-empty-array
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-array-uncontextual-empty.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --xfail "llvm-jit=empty array literals require a concrete contextual element type"
            --xfail "llvm-aot=empty array literals require a concrete contextual element type"
            --xfail-stderr-contains "llvm-jit=requires exact contextual element metadata"
            --xfail-stderr-contains "llvm-aot=requires exact contextual element metadata"
        )
        add_ny_route_test(
            ny.routes.native-rejects-array-literal-stack-underflow
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-array-literal-stack-underflow.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=malformed array literals cannot consume a partial operand stack"
            --xfail "llvm-aot=malformed array literals cannot consume a partial operand stack"
            --xfail-stderr-contains "llvm-jit=the NIL operand stack underflowed while collecting them"
            --xfail-stderr-contains "llvm-aot=the NIL operand stack underflowed while collecting them"
        )
        foreach(ny_array_reject IN ITEMS signature-mismatch extra-parameter bool-index bool-size)
            if(ny_array_reject MATCHES "^bool-")
                set(ny_array_stderr "native-array-intrinsic-parameter.stderr")
            else()
                set(ny_array_stderr "native-array-intrinsic-signature.stderr")
            endif()
            add_ny_route_test(
                ny.routes.reject-array-intrinsic-${ny_array_reject}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-array-intrinsic-${ny_array_reject}.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
                --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${ny_array_stderr}"
                --expected-exit 1
                --routes compile-reject
                --compiler-arg=--no-typecheck
            )
        endforeach()
        add_ny_route_test(
            ny.routes.native-array-intrinsic-bounds
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-array-intrinsic-bounds.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-array-intrinsic-bounds.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
        )
        add_ny_route_test(
            ny.routes.native-array-intrinsic-new
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-array-intrinsic-new.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-array-intrinsic-new.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
        )
        add_ny_route_test(
            ny.routes.native-stdlib-array-wrappers
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-stdlib-array-wrappers.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-stdlib-array-wrappers.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.native-rejects-unknown-intrinsic
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-rejects-unknown-intrinsic.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --xfail "llvm-jit=unknown native intrinsics must fail closed"
            --xfail "llvm-aot=unknown native intrinsics must fail closed"
            --xfail-stderr-contains "llvm-jit=unsupported native annotation '@intrinsic(\"ny.tests.native.unknown\")'"
            --xfail-stderr-contains "llvm-aot=unsupported native annotation '@intrinsic(\"ny.tests.native.unknown\")'"
        )
        add_ny_route_test(
            ny.routes.native-rejects-unknown-interop
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-rejects-unknown-interop.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --xfail "llvm-jit=unknown native interop libraries must fail closed"
            --xfail "llvm-aot=unknown native interop libraries must fail closed"
            --xfail-stderr-contains "llvm-jit=external interop library 'ny_tests_missing_native_library'"
            --xfail-stderr-contains "llvm-aot=external interop library 'ny_tests_missing_native_library'"
        )
        add_ny_route_test(
            ny.routes.native-rejects-multiple-dispatch-annotations
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-rejects-multiple-dispatch-annotations.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-rejects-multiple-dispatch-annotations.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.reject-multiple-dispatch-math
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-multiple-dispatch-math.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-multiple-dispatch-math.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.native-rejects-embedded-nul-text
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-rejects-embedded-nul-text.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --xfail "llvm-jit=the native text ABI requires NUL-free values"
            --xfail "llvm-aot=the native text ABI requires NUL-free values"
            --xfail-stderr-contains "llvm-jit=contains an embedded NUL byte"
            --xfail-stderr-contains "llvm-aot=contains an embedded NUL byte"
        )
        add_ny_route_test(
            ny.routes.native-dead-embedded-nul-text
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-dead-embedded-nul-text.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-dead-embedded-nul-text.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.native-raw-pointer-layout
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-raw-pointer-layout.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-raw-pointer-layout.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.native-raw-pointer-layout-unmanaged
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-raw-pointer-layout.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-raw-pointer-layout.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--unmanaged
        )
        add_ny_route_test(
            ny.routes.native-pointer-arithmetic
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-pointer-arithmetic.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-pointer-arithmetic.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.native-pointer-arithmetic-unmanaged
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-pointer-arithmetic.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-pointer-arithmetic.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--unmanaged
        )
        add_ny_route_test(
            ny.routes.pointer-comparisons
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/pointer-comparisons.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/pointer-comparisons.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.pointer-comparisons-unmanaged
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/pointer-comparisons.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/pointer-comparisons.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--unmanaged
        )
        add_ny_route_test(
            ny.routes.native-rejects-pointer-comparison-mismatch
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-pointer-comparison-mismatch.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=raw-pointer comparisons require identical element metadata"
            --xfail "llvm-aot=raw-pointer comparisons require identical element metadata"
            --xfail-stderr-contains "llvm-jit=CMP_EQ raw-pointer operands must have identical exact"
            --xfail-stderr-contains "llvm-aot=CMP_EQ raw-pointer operands must have identical exact"
        )
        add_ny_route_test(
            ny.routes.pointer-one-past-identity
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/pointer-one-past-identity.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/pointer-one-past-identity.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.pointer-one-past-identity-unmanaged
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/pointer-one-past-identity.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/pointer-one-past-identity.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--unmanaged
        )
        add_ny_route_test(
            ny.routes.native_cli_array_primitives
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native_cli_array_primitives.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native_cli_array_primitives.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.native_cli_text_console
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native_cli_text_console.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native_cli_text_console.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native_cli_text_console.stderr"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.native_cli_numeric_conversions
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native_cli_numeric_conversions.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native_cli_numeric_conversions.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.native_cli_secure_byte_io
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native_cli_secure_byte_io.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native_cli_secure_byte_io.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.u8-canonicalization
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/u8-canonicalization.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/u8-canonicalization.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.u8-canonicalization-unmanaged
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/u8-canonicalization.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/u8-canonicalization.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--unmanaged
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.native-allocation-size-guard
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-allocation-size-guard.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-allocation-size-guard.stderr"
            --expected-exit 1
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
        )
        add_ny_route_test(
            ny.routes.array-bounds-consistency
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/array-bounds-consistency.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/array-bounds-consistency.stdout"
            --expected-exit 0
            --routes all
        )
        # The opt-in counterpart to array-bounds-consistency above. That test
        # pins the silence; this one pins the diagnostic you get when you ask
        # for it, so the two cannot drift apart unnoticed. VM route only: the
        # strict check lives in the VM's GET_INDEX/SET_INDEX, not the LLVM
        # backend, which has its own bounds path.
        add_ny_route_test(
            ny.routes.array-bounds-strict
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/array-bounds-strict.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/array-bounds-strict.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/array-bounds-strict.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter
        )
        set_tests_properties(ny.routes.array-bounds-strict
            PROPERTIES ENVIRONMENT "NIL_STRICT_BOUNDS=1")

        # The crash artifact fires automatically, so nothing in a normal run
        # asks for it -- which is exactly how it silently stopped working
        # before (ny_crash.ny existed for months and was never called). This
        # asserts the file appears, and that asking for it adds the notice.
        add_test(NAME nil.project-edition
                 COMMAND "${CMAKE_COMMAND}"
                     -DNILBUILD=$<TARGET_FILE:nilbuild>
                     -DCOMPILER=$<TARGET_FILE:nilcompiler>
                     -DINTERPRETER=$<TARGET_FILE:nilinterpreter>
                     -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/project_edition.cmake")

        add_test(NAME nil.crash-artifact
                 COMMAND "${CMAKE_COMMAND}"
                     -DINTERPRETER=$<TARGET_FILE:nilinterpreter>
                     -DCOMPILER=$<TARGET_FILE:nilcompiler>
                     -DSOURCE=${CMAKE_CURRENT_SOURCE_DIR}/tests/language/array-bounds-strict.ny
                     -P "${CMAKE_CURRENT_SOURCE_DIR}/tests/crash_artifact.cmake")

        add_ny_route_test(
            ny.routes.empty-array-contexts
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/empty-array-contexts.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/empty-array-contexts.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.variadic-parameters
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/variadic-parameters.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/variadic-parameters.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.native_u8_handle_abi
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-unsupported-byte-handle.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-unsupported-byte-handle.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
        )
        add_ny_route_test(
            ny.routes.native-reachability-ignores-unused
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-reachability-unused.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-reachability-unused.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
        )
        add_ny_route_test(
            ny.routes.native-rejects-reachable-duplicate-function
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-rejects-reachable-duplicate-function.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=reachable duplicate native function names are ambiguous"
            --xfail "llvm-aot=reachable duplicate native function names are ambiguous"
            --xfail-stderr-contains "llvm-jit=directly called function name 'duplicate_native_target' is ambiguous (2 NIL definitions)"
            --xfail-stderr-contains "llvm-aot=directly called function name 'duplicate_native_target' is ambiguous (2 NIL definitions)"
        )
        add_ny_route_test(
            ny.routes.native-rejects-duplicate-main
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-rejects-duplicate-main.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=duplicate native entry points are ambiguous"
            --xfail "llvm-aot=duplicate native entry points are ambiguous"
            --xfail-stderr-contains "llvm-jit=root function name 'main' is ambiguous (2 NIL definitions)"
            --xfail-stderr-contains "llvm-aot=root function name 'main' is ambiguous (2 NIL definitions)"
        )
        add_ny_route_test(
            ny.routes.native_reachable_u8_function
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-reachability-reachable-function.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-reachability-reachable-function.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
        )
        add_ny_route_test(
            ny.routes.native_reachable_u8_struct
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-reachability-reachable-struct.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-reachability-reachable-struct.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
        )
        add_ny_route_test(
            ny.routes.typed-text-global
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-text-global.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-text-global.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.native-rejects-undefined-call
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-undefined-call.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-undefined-call.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=The frontend must reject a call statement with an unknown return contract"
            --xfail "llvm-aot=The frontend must reject a call statement with an unknown return contract"
            --xfail-stderr-contains "llvm-jit=cannot determine the return contract"
            --xfail-stderr-contains "llvm-aot=cannot determine the return contract"
        )
        add_ny_route_test(
            ny.routes.native-rejects-invalid-call-arity
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-invalid-call-arity.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-invalid-call-arity.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM must reject CALL arity that disagrees with the callee"
            --xfail "llvm-aot=LLVM must reject CALL arity that disagrees with the callee"
            --xfail-stderr-contains "llvm-jit=but the callee declares 2"
            --xfail-stderr-contains "llvm-aot=but the callee declares 2"
        )
        add_ny_route_test(
            ny.routes.native-rejects-main-parameters
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-main-parameters.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--no-typecheck
            --xfail "llvm-jit=LLVM must reject a parameterized process entry point"
            --xfail "llvm-aot=LLVM must reject a parameterized process entry point"
            --xfail-stderr-contains "llvm-jit=entry function 'main' must declare 0 parameters"
            --xfail-stderr-contains "llvm-aot=entry function 'main' must declare 0 parameters"
        )
        add_ny_route_test(
            ny.routes.global-assignment
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/global-assignment.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/global-assignment.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.module-local-call-resolution
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/module-local-call-resolution.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/module-local-call-resolution.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/tests/language/module-local-call-collision.ny
        )
        add_ny_route_test(
            ny.routes.internal-label-collision
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/internal-label-collision.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/internal-label-collision.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.range-continue
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/range-continue.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/range-continue.stdout"
            --expected-exit 0
            --routes all
        )
        add_ny_route_test(
            ny.routes.variant-spelling
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/variant-spelling.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/variant-spelling.stdout"
            --expected-exit 0
            --routes all
        )
        foreach(enum_frontend IN ITEMS ny matrix)
            if(enum_frontend STREQUAL "ny")
                set(enum_fixture qualified-enum-patterns)
            else()
                set(enum_fixture qualified-enum-patterns-matrix)
            endif()
            add_ny_route_test(
                ny.routes.${enum_fixture}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${enum_fixture}.${enum_frontend}"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${enum_fixture}.stdout"
                --expected-exit 0
                --routes all
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
            if(TARGET nilassembler AND TARGET nillinker)
                add_test(
                    NAME ny.tools.${enum_fixture}
                    COMMAND "${Python3_EXECUTABLE}"
                            "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_toolchain_pipeline.py"
                            --compiler $<TARGET_FILE:nilcompiler>
                            --assembler $<TARGET_FILE:nilassembler>
                            --linker $<TARGET_FILE:nillinker>
                            --runtime $<TARGET_FILE:nilruntime>
                            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${enum_fixture}.${enum_frontend}"
                            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${enum_fixture}.stdout"
                            --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                            --work-dir "${CMAKE_CURRENT_BINARY_DIR}/tests/tools"
                )
                set_tests_properties(ny.tools.${enum_fixture} PROPERTIES
                    LABELS "tools;native;rc" SKIP_RETURN_CODE 77 TIMEOUT 240)
            endif()
        endforeach()
        add_test(
            NAME ny.qualified-enum-contract
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/qualified_enum_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --llvm "${NIL_ENABLE_LLVM}"
        )
        set_tests_properties(ny.qualified-enum-contract PROPERTIES
            LABELS "typecheck;analysis;rc" TIMEOUT 240)
        foreach(parity_fixture IN ITEMS scientific-literals scientific-literals-matrix
                                        formatted-text formatted-text-matrix
                                        tuple-arrays tuple-arrays-matrix
                                        record-array-references-matrix
                                        text-patterns text-patterns-matrix
                                        pattern-operations pattern-operations-matrix
                                        nildata-roundtrip nildata-roundtrip-matrix
                                        indexed-expression-types
                                        bugpass-allocation-types
                                        bugpass-grouped-expressions
                                        bugpass-constructor-context
                                        bugpass-call-context
                                        collected-queries collected-queries-matrix
                                        markup markup-matrix
                                        signed-numbers-matrix
                                        integer-literal-widths integer-literal-widths-matrix
                                        unsigned-scalars unsigned-scalars-matrix
                                        checked-text-spans checked-text-spans-matrix
                                        pack-bgr24 pack-bgr24-matrix
                                        split-limits split-limits-matrix
                                        checked-i64-conversion checked-i64-conversion-matrix
                                        average-f64 average-f64-matrix
                                        semantic-versions-matrix)
            if(parity_fixture MATCHES "-matrix$")
                set(parity_frontend matrix)
            else()
                set(parity_frontend ny)
            endif()
            add_ny_route_test(
                ny.routes.${parity_fixture}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${parity_fixture}.${parity_frontend}"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${parity_fixture}.stdout"
                --expected-exit 0
                --routes all
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
            if(TARGET nilassembler AND TARGET nillinker)
                add_test(
                    NAME ny.tools.${parity_fixture}
                    COMMAND "${Python3_EXECUTABLE}"
                            "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/native_toolchain_pipeline.py"
                            --compiler $<TARGET_FILE:nilcompiler>
                            --assembler $<TARGET_FILE:nilassembler>
                            --linker $<TARGET_FILE:nillinker>
                            --runtime $<TARGET_FILE:nilruntime>
                            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${parity_fixture}.${parity_frontend}"
                            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${parity_fixture}.stdout"
                            --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                            --work-dir "${CMAKE_CURRENT_BINARY_DIR}/tests/tools"
                )
                set_tests_properties(ny.tools.${parity_fixture} PROPERTIES
                    LABELS "tools;native;rc" SKIP_RETURN_CODE 77 TIMEOUT 240)
            endif()
        endforeach()
        add_test(NAME nil.nildata-cli-contract
            COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/nildata_cli_contract.py"
                --compiler $<TARGET_FILE:nilcompiler>)
        set_tests_properties(nil.nildata-cli-contract PROPERTIES LABELS "serialization;tools;rc" TIMEOUT 120)
        add_test(NAME nil.nildata-intrinsic-contract
            COMMAND "${Python3_EXECUTABLE}"
                "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/nildata_intrinsic_contract.py"
                --interpreter $<TARGET_FILE:nilinterpreter>
                --assembler $<TARGET_FILE:nilassembler>
                --linker $<TARGET_FILE:nillinker>
                --runtime $<TARGET_FILE:nilruntime>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.nildata-intrinsic-contract PROPERTIES LABELS "serialization;native;interpreter;rc" TIMEOUT 120)
        foreach(bugpass_contract IN ITEMS lexer argument)
            add_test(NAME nil.bugpass-${bugpass_contract}-contract
                COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/bugpass_${bugpass_contract}_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --llvm "${NIL_ENABLE_LLVM}")
            set_tests_properties(nil.bugpass-${bugpass_contract}-contract PROPERTIES
                LABELS "typecheck;analysis;native;interpreter;rc" TIMEOUT 300)
        endforeach()
        if(TARGET nilassembler AND TARGET nillinker)
            add_test(NAME nil.regex-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/regex_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --assembler $<TARGET_FILE:nilassembler> --linker $<TARGET_FILE:nillinker>
                    --runtime $<TARGET_FILE:nilruntime> --llvm "${NIL_ENABLE_LLVM}")
            set_tests_properties(nil.regex-contract PROPERTIES
                LABELS "ny;matrix;patterns;native;interpreter" TIMEOUT 300)
            add_test(NAME nil.pattern-operations-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/pattern_operations_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --assembler $<TARGET_FILE:nilassembler> --linker $<TARGET_FILE:nillinker>
                    --runtime $<TARGET_FILE:nilruntime> --llvm "${NIL_ENABLE_LLVM}")
            set_tests_properties(nil.pattern-operations-contract PROPERTIES
                LABELS "ny;patterns;native;interpreter;rc" TIMEOUT 300)
        endif()
        add_test(NAME nil.pattern-declaration-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/pattern_declaration_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.pattern-declaration-contract PROPERTIES
            LABELS "ny;matrix;patterns;imports;native;interpreter" TIMEOUT 180)
        add_test(NAME nil.unicode-text-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/unicode_text_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src")
        set_tests_properties(nil.unicode-text-contract PROPERTIES LABELS "ny;matrix;text;interpreter" TIMEOUT 120)
        add_test(NAME nil.query-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/query_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.query-contract PROPERTIES
            LABELS "ny;matrix;queries;native;interpreter" TIMEOUT 300)
        add_test(NAME nil.formatted-text-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/formatted_text_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.formatted-text-contract PROPERTIES
            LABELS "ny;matrix;analysis;interpolation" TIMEOUT 120)
        add_test(NAME nil.markup-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/markup_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src" --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.markup-contract PROPERTIES
            LABELS "matrix;markup;analysis;native;interpreter;rc" TIMEOUT 300)
        if(TARGET nilassembler AND TARGET nillinker)
            add_test(NAME nil.formatted-nil-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/formatted_nil_contract.py"
                    --interpreter $<TARGET_FILE:nilinterpreter> --assembler $<TARGET_FILE:nilassembler>
                    --linker $<TARGET_FILE:nillinker> --runtime $<TARGET_FILE:nilruntime>
                    --llvm "${NIL_ENABLE_LLVM}")
            set_tests_properties(nil.formatted-nil-contract PROPERTIES
                LABELS "nil;native;interpreter;interpolation" TIMEOUT 120)
        endif()
        add_test(NAME nil.tuple-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/tuple_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.tuple-contract PROPERTIES
            LABELS "ny;matrix;analysis;tuples;routes" TIMEOUT 180)
        add_test(NAME nil.tuple-array-contract
            COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/tuple_array_contract.py"
                --compiler $<TARGET_FILE:nilcompiler> --interpreter $<TARGET_FILE:nilinterpreter>
                --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                --llvm "${NIL_ENABLE_LLVM}")
        set_tests_properties(nil.tuple-array-contract PROPERTIES
            LABELS "ny;matrix;analysis;tuples;arrays;routes" TIMEOUT 240)
        if(TARGET nilassembler AND TARGET nillinker)
            add_test(NAME nil.tuple-array-nil-contract
                COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/tuple_array_nil_contract.py"
                    --interpreter $<TARGET_FILE:nilinterpreter> --assembler $<TARGET_FILE:nilassembler>
                    --linker $<TARGET_FILE:nillinker> --runtime $<TARGET_FILE:nilruntime>
                    --llvm "${NIL_ENABLE_LLVM}")
            set_tests_properties(nil.tuple-array-nil-contract PROPERTIES
                LABELS "nil;native;interpreter;arrays;tuples" TIMEOUT 120)
        endif()
        add_test(
            NAME ny.scientific-literals-contract
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/scientific_literals_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --llvm "${NIL_ENABLE_LLVM}"
        )
        set_tests_properties(ny.scientific-literals-contract PROPERTIES
            LABELS "typecheck;analysis;rc" TIMEOUT 120)
        add_test(
            NAME matrix.signed-numbers-contract
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/matrix_signed_numbers_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --llvm "${NIL_ENABLE_LLVM}"
        )
        set_tests_properties(matrix.signed-numbers-contract PROPERTIES
            LABELS "matrix;typecheck;analysis;rc" TIMEOUT 120)
        add_test(
            NAME ny.integer-literals-contract
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/integer_literals_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --llvm "${NIL_ENABLE_LLVM}"
        )
        set_tests_properties(ny.integer-literals-contract PROPERTIES
            LABELS "typecheck;analysis;rc" TIMEOUT 180)
        add_test(
            NAME ny.checked-integer-conversion-contract
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/checked_integer_conversion_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --llvm "${NIL_ENABLE_LLVM}"
        )
        set_tests_properties(ny.checked-integer-conversion-contract PROPERTIES
            LABELS "native;rc" SKIP_RETURN_CODE 77 TIMEOUT 120)
        add_ny_route_test(
            ny.routes.canonical-option-result-methods
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/canonical-option-result-methods.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/canonical-option-result-methods.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.generic-static-inference
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/generic-static-inference.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/generic-static-inference.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.text-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/text-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/text-runtime.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.ascii-case
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/ascii-case.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/ascii-case.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.file-stream-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/file-stream-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/file-stream-runtime.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.io-path-file-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/io-path-file-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/io-path-file-runtime.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/io-path-file-runtime.stderr"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        foreach(nil_math_fixture IN ITEMS vector-norms vector-norms-matrix random-generators random-generators-matrix)
            if(nil_math_fixture MATCHES "-matrix$")
                set(nil_math_suffix matrix)
            else()
                set(nil_math_suffix ny)
            endif()
            add_ny_route_test(
                ny.routes.${nil_math_fixture}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_math_fixture}.${nil_math_suffix}"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_math_fixture}.stdout"
                --expected-exit 0
                --routes all
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endforeach()
        foreach(nil_entropy_fixture IN ITEMS secure-hex secure-hex-matrix)
            if(nil_entropy_fixture MATCHES "-matrix$")
                set(nil_entropy_suffix matrix)
            else()
                set(nil_entropy_suffix ny)
            endif()
            add_ny_route_test(
                ny.routes.${nil_entropy_fixture}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_entropy_fixture}.${nil_entropy_suffix}"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${nil_entropy_fixture}.stdout"
                --expected-exit 0
                --routes all
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endforeach()
        add_ny_route_test(
            ny.routes.math-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/math-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/math-runtime.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_test(
            NAME ny.random-range-contract
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/tests/tools/random_range_contract.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --stdlib "${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src"
                    --llvm "${NIL_ENABLE_LLVM}"
        )
        # This case performs a full native link per fixture, and linking is
        # several times slower on Windows -- process creation costs more and a
        # scanner inspects every executable as it appears. Measured alone:
        # 25s on Linux, 117s on Windows. 180s left Linux 7x of headroom and
        # Windows 1.5x, so it timed out there under ctest --parallel 8 while
        # passing on its own. The budget is a guard against a hang, not a
        # performance assertion, so give it room on the slower host.
        set_tests_properties(ny.random-range-contract PROPERTIES
            LABELS "stdlib;runtime;rc" TIMEOUT 600)
        add_ny_route_test(
            ny.routes.math-invalid-range-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/math-invalid-range-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/math-invalid-range-runtime.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.raster-info
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/raster-info.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/raster-info.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.security-base64-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/security-base64-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/security-base64-runtime.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        if(NIL_ENABLE_OPENSSL_TLS)
            add_ny_route_test(
                matrix.routes.security-mac
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/io/security_mac.matrix"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
                --expected-exit 0
                --routes text-interpreter,binary-interpreter
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endif()
        add_ny_route_test(
            ny.routes.reject-unbacked-io-security
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-unbacked-io-security.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-unbacked-io-security.stderr"
            --expected-exit 1
            --routes compile-reject
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.core-convert-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-convert-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-convert-runtime.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.core-convert-reject
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-convert-reject.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-convert-reject.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        function(add_ny_core_convert_reject_test test_name scenario stderr_name)
            add_ny_route_test(
                "${test_name}"
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-convert-edge-reject.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
                --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${stderr_name}"
                --expected-exit 1
                --routes text-interpreter,binary-interpreter
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
                --program-arg=${scenario}
            )
        endfunction()
        add_ny_core_convert_reject_test(
            ny.routes.core-convert-i64-overflow-reject
            i64-overflow
            core-convert-i64-overflow-reject.stderr
        )
        add_ny_core_convert_reject_test(
            ny.routes.core-convert-nonfinite-reject
            nonfinite-f64
            core-convert-nonfinite-reject.stderr
        )
        add_ny_core_convert_reject_test(
            ny.routes.core-convert-base-reject
            invalid-base
            core-convert-base-reject.stderr
        )
        add_ny_core_convert_reject_test(
            ny.routes.core-convert-scalar-reject
            invalid-scalar
            core-convert-scalar-reject.stderr
        )
        add_ny_core_convert_reject_test(
            ny.routes.core-convert-multiple-scalars-reject
            multiple-scalars
            core-convert-multiple-scalars-reject.stderr
        )
        add_ny_core_convert_reject_test(
            ny.routes.core-convert-odd-hex-reject
            odd-hex
            core-convert-odd-hex-reject.stderr
        )
        add_ny_core_convert_reject_test(
            ny.routes.core-convert-precision-reject
            precision
            core-convert-precision-reject.stderr
        )
        add_ny_route_test(
            ny.routes.core-behavior-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-behavior-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-behavior-runtime.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.generic-free-function-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/generic-free-function-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/generic-free-function-runtime.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/tests/fixtures/generic-sdk
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.core-assert-reject
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-assert-reject.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-assert-reject.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        function(add_ny_core_comparison_reject_test test_name scenario stderr_name)
            add_ny_route_test(
                "${test_name}"
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-aggregate-comparison-reject.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
                --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${stderr_name}"
                --expected-exit 1
                --routes text-interpreter,binary-interpreter
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
                --program-arg=${scenario}
            )
        endfunction()
        add_ny_core_comparison_reject_test(
            ny.routes.core-struct-equality-reject
            struct-equality
            core-struct-equality-reject.stderr
        )
        add_ny_route_test(
            ny.routes.core-enum-equality-reject
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/matrix/diagnostics/choice-comparison-twin.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-enum-equality-reject.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--no-typecheck
        )
        add_ny_core_comparison_reject_test(
            ny.routes.core-array-equality-reject
            array-equality
            core-array-equality-reject.stderr
        )
        add_ny_core_comparison_reject_test(
            ny.routes.core-aggregate-order-reject
            aggregate-order
            core-aggregate-order-reject.stderr
        )
        function(add_ny_core_algorithm_reject_test test_name scenario stderr_name)
            add_ny_route_test(
                "${test_name}"
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-algorithm-reject.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
                --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${stderr_name}"
                --expected-exit 1
                --routes text-interpreter,binary-interpreter
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
                --program-arg=${scenario}
            )
        endfunction()
        add_ny_core_algorithm_reject_test(
            ny.routes.core-algorithm-reject
            factorial-negative
            core-algorithm-reject.stderr
        )
        add_ny_core_algorithm_reject_test(
            ny.routes.core-factorial-overflow-reject
            factorial-overflow
            core-factorial-overflow-reject.stderr
        )
        add_ny_core_algorithm_reject_test(
            ny.routes.core-clamp-reject
            clamp-range
            core-clamp-reject.stderr
        )
        add_ny_core_algorithm_reject_test(
            ny.routes.core-division-zero-reject
            division-zero
            core-division-zero-reject.stderr
        )
        add_ny_core_algorithm_reject_test(
            ny.routes.core-division-overflow-reject
            division-overflow
            core-division-overflow-reject.stderr
        )
        add_ny_core_algorithm_reject_test(
            ny.routes.core-negative-power-reject
            negative-power
            core-negative-power-reject.stderr
        )
        add_ny_core_algorithm_reject_test(
            ny.routes.core-power-overflow-reject
            power-overflow
            core-power-overflow-reject.stderr
        )
        add_ny_core_algorithm_reject_test(
            ny.routes.core-absolute-overflow-reject
            absolute-overflow
            core-absolute-overflow-reject.stderr
        )
        foreach(absolute_frontend IN ITEMS ny matrix)
            if(absolute_frontend STREQUAL "ny")
                set(absolute_fixture core-absolute-i64-overflow)
            else()
                set(absolute_fixture core-absolute-i64-overflow-matrix)
            endif()
            add_ny_route_test(
                ny.routes.${absolute_fixture}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${absolute_fixture}.${absolute_frontend}"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
                --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-absolute-i64-overflow.stderr"
                --expected-exit 1
                --routes text-interpreter,binary-interpreter,bundle-text,bundle-binary
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
            if(NIL_ENABLE_LLVM)
                add_ny_route_test(
                    ny.routes.native-${absolute_fixture}
                    --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/${absolute_fixture}.${absolute_frontend}"
                    --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
                    --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-absolute-i64-overflow.native.stderr"
                    --expected-exit 1
                    --routes llvm-jit,llvm-aot
                    --compiler-arg=--sdk-path
                    --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
                )
            endif()
        endforeach()
        add_ny_core_algorithm_reject_test(
            ny.routes.core-gcd-overflow-reject
            gcd-overflow
            core-gcd-overflow-reject.stderr
        )
        add_ny_route_test(
            ny.routes.core-option-unwrap-reject
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-option-unwrap-reject.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/core-option-unwrap-reject.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.system-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/system-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/system-runtime.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.system-arguments-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/system-arguments-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/system-arguments-runtime.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            --program-arg=alpha
            --program-arg=
            --program-arg=--looks-like-an-option
        )
        add_ny_route_test(
            ny.routes.native-system-arguments-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-system-arguments-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-system-arguments-runtime.stdout"
            --expected-exit 0
            --routes llvm-jit,llvm-aot
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            --program-arg=alpha
            --program-arg=
            --program-arg=--help
        )
        add_ny_route_test(
            ny.routes.compiler-rejects-program-arguments
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/smoke/hello.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-program-arguments-route.stderr"
            --expected-exit 1
            --routes compile-reject
            --program-arg=--help
        )
        add_ny_route_test(
            ny.routes.native-aot-rejects-program-arguments
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/smoke/hello.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/native-program-arguments-route.stderr"
            --expected-exit 1
            --routes compile-reject
            --compiler-arg=--native
            --program-arg=--help
        )
        add_ny_route_test(
            ny.routes.system-argument-reject
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/system-argument-reject.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/system-argument-reject.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.system-exit-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/system-exit-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/system-exit-runtime.stdout"
            --expected-exit 7
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.system-exit-code-reject
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/system-exit-code-reject.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/system-exit-code-reject.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        foreach(gc_growth_mode IN ITEMS safe unsafe)
            add_ny_route_test(
                ny.routes.gc-array-growth-${gc_growth_mode}
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/gc-array-growth.ny"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/gc-array-growth.stdout"
                --expected-exit 0
                --routes text-interpreter,binary-interpreter
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
                --interpreter-arg=--memory-mode=${gc_growth_mode}
                --program-arg=${gc_growth_mode}
            )
        endforeach()
        add_ny_route_test(
            ny.routes.gc-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/gc-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/gc-runtime.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            --interpreter-arg=--memory-mode=safe
        )
        add_ny_route_test(
            ny.routes.pointer-interior-gc
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/pointer-interior-gc.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/pointer-interior-gc.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            --interpreter-arg=--memory-mode=safe
        )
        add_ny_route_test(
            ny.routes.gc-unsafe-reject
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/gc-unsafe-reject.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/gc-unsafe-reject.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.collections-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/collections-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/collections-runtime.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.db-query-builder-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/db-query-builder-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/db-query-builder-runtime.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --with-stdlib
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.http-values-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/http-values-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/http-values-runtime.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --with-stdlib
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.reject-unbacked-db-net
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-unbacked-db-net.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-unbacked-db-net.stderr"
            --expected-exit 1
            --routes compile-reject
            --with-stdlib
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.threading-sleep
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/threading-sleep.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/threading-sleep.stdout"
            --expected-exit 0
            --routes all
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.text-array-values
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/text-array-values.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/text-array-values.stdout"
            --expected-exit 0
            --routes all
        )
        foreach(iteration_surface IN ITEMS ny matrix)
            add_ny_route_test(
                ${iteration_surface}.routes.unsupported-record-iteration
                --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/unsupported-record-iteration.${iteration_surface}"
                --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/unsupported-record-iteration.stdout"
                --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/unsupported-record-iteration.stderr"
                --expected-exit 1
                --routes text-interpreter,binary-interpreter
                --compiler-arg=--sdk-path
                --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
            )
        endforeach()
        add_ny_route_test(
            ny.routes.datetime-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/datetime-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/datetime-runtime.stdout"
            --expected-exit 0
            --routes all
            --with-stdlib
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.diagnostics-logging
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/diagnostics-logging.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/diagnostics-logging.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --with-stdlib
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.diagnostics-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/diagnostics-runtime.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/diagnostics-runtime.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --with-stdlib
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.nydata-roundtrip
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/nydata-roundtrip.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/nydata-roundtrip.stdout"
            --expected-exit 0
            --routes text-interpreter,binary-interpreter
            --with-stdlib
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.runtime-error
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/runtime_error.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/runtime_error.stderr"
            --expected-exit 1
            --routes all
        )
        add_ny_route_test(
            ny.routes.reject-source
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/invalid_source.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/invalid_source.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.reject-inline-assembly
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-inline-assembly.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-inline-assembly.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.reject-unchecked-faults
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-unchecked-faults.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-unchecked-faults.stderr"
            --expected-exit 1
            --routes compile-reject
            --compiler-arg=--no-typecheck
        )
        add_ny_route_test(
            ny.routes.reject-error-propagation
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-error-propagation.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-error-propagation.stderr"
            --expected-exit 1
            --routes compile-reject
            --compiler-arg=--no-typecheck
        )
        add_ny_route_test(
            ny.routes.reject-compiler-intrinsics
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-compiler-intrinsics.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-compiler-intrinsics.stderr"
            --expected-exit 1
            --routes compile-reject
            --compiler-arg=--no-typecheck
        )
        add_ny_route_test(
            ny.routes.reject-unbacked-concurrency
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-unbacked-concurrency.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-unbacked-concurrency.stderr"
            --expected-exit 1
            --routes compile-reject
            --compiler-arg=--sdk-path
            --compiler-arg=${CMAKE_CURRENT_SOURCE_DIR}/nilstd/src
        )
        add_ny_route_test(
            ny.routes.reject-structured-match-pattern
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-structured-match-pattern.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-structured-match-pattern.stderr"
            --expected-exit 1
            --routes compile-reject
            --compiler-arg=--no-typecheck
        )
        add_ny_route_test(
            ny.routes.reject-unlowered-ast-fallbacks
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-unlowered-ast-fallbacks.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-unlowered-ast-fallbacks.stderr"
            --expected-exit 1
            --routes compile-reject
            --compiler-arg=--no-typecheck
        )
        add_ny_route_test(
            ny.routes.reject-default-argument
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-default-argument.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-default-argument.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.reject-unbounded-generic-member
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-unbounded-generic-member.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-unbounded-generic-member.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.reject-generic-inference-conflict
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-generic-inference-conflict.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-generic-inference-conflict.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.reject-pointer-arithmetic
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-pointer-arithmetic.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-pointer-arithmetic.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.reject-pointer-assignment
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-pointer-assignment.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-pointer-assignment.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.reject-too-few-arguments
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-too-few-arguments.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-too-few-arguments.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.reject-too-many-arguments
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-too-many-arguments.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-too-many-arguments.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.reject-main-parameters
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-main-parameters.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-main-parameters.stderr"
            --expected-exit 1
            --routes compile-reject
        )
        add_ny_route_test(
            ny.routes.reject-call-arity-at-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-too-few-arguments.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-too-few-arguments.runtime.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter,bundle-text,bundle-binary
            --compiler-arg=--no-typecheck
        )
        add_ny_route_test(
            ny.routes.reject-builtin-arity-at-runtime
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-string-len-missing-receiver.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/language/reject-string-len-missing-receiver.runtime.stderr"
            --expected-exit 1
            --routes text-interpreter,binary-interpreter,bundle-text,bundle-binary
            --compiler-arg=--no-typecheck
        )
        add_ny_route_test(
            ny.routes.reject-source-as-nil
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/route_smoke.ny"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/source_input.stderr"
            --expected-exit 1
            --routes interpreter-reject
        )
        add_ny_route_test(
            ny.routes.reject-invalid-nil
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/invalid_text.nil.in"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/invalid_text.stderr"
            --expected-exit 1
            --routes interpreter-reject
        )
        add_ny_route_test(
            ny.routes.reject-unknown-opcode
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/unknown_opcode.nil.in"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/unknown_opcode.stderr"
            --expected-exit 1
            --routes interpreter-reject
        )
        add_ny_route_test(
            ny.routes.reject-missing-main
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/missing_main.nil.in"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/missing_main.stderr"
            --expected-exit 1
            --routes interpreter-reject
        )
        add_ny_route_test(
            ny.routes.reject-duplicate-label
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/duplicate_label.nil.in"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/duplicate_label.stderr"
            --expected-exit 1
            --routes interpreter-reject
        )
        add_ny_route_test(
            ny.routes.reject-fake-main-label
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/fake_main_label.nil.in"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/missing_main.stderr"
            --expected-exit 1
            --routes interpreter-reject
        )
        add_ny_route_test(
            ny.routes.reject-missing-operand
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/missing_operand.nil.in"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/missing_operand.stderr"
            --expected-exit 1
            --routes interpreter-reject
        )
        add_ny_route_test(
            ny.routes.reject-main-parameters-nil
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/main-parameters.nil.in"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/main-parameters.stderr"
            --expected-exit 1
            --routes interpreter-reject
        )
        add_ny_route_test(
            ny.routes.reject-integer-division-overflow
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/integer-division-overflow.nil.in"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/integer-division-overflow.stderr"
            --expected-exit 1
            --routes interpreter-reject
        )
        add_ny_route_test(
            ny.routes.reject-integer-modulo-overflow
            --source "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/integer-modulo-overflow.nil.in"
            --expected-stdout "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/empty.stdout"
            --expected-stderr "${CMAKE_CURRENT_SOURCE_DIR}/tests/routes/integer-modulo-overflow.stderr"
            --expected-exit 1
            --routes interpreter-reject
        )

        # Exercise the production applications through every backend that this
        # build actually contains. LLVM-disabled builds retain the four
        # interpreter/bundle routes instead of reporting false native failures.
        set(
            NY_APPLICATION_ROUTES
            "text-interpreter,binary-interpreter,bundle-text,bundle-binary"
        )
        get_target_property(
            NILCOMPILER_CORE_COMPILE_DEFINITIONS
            nilcompiler_core
            COMPILE_DEFINITIONS
        )
        if("NY_HAS_LLVM=1" IN_LIST NILCOMPILER_CORE_COMPILE_DEFINITIONS)
            set(NY_APPLICATION_ROUTES "all")
        endif()

        add_test(
            NAME ny.applications.matrix
            COMMAND "${Python3_EXECUTABLE}"
                    "${CMAKE_CURRENT_SOURCE_DIR}/examples/applications/run_suite.py"
                    --compiler $<TARGET_FILE:nilcompiler>
                    --interpreter $<TARGET_FILE:nilinterpreter>
                    --routes "${NY_APPLICATION_ROUTES}"
                    --output-dir "${CMAKE_CURRENT_BINARY_DIR}/tests/applications"
        )
        set_tests_properties(
            ny.applications.matrix
            PROPERTIES
                LABELS "applications;routes"
                TIMEOUT 120
        )
    endif()
endif()

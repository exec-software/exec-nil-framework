cmake_minimum_required(VERSION 3.20)

include("${CMAKE_CURRENT_LIST_DIR}/../cmake/NilVersion.cmake")
set(NILCOMPILER_STANDALONE OFF)
if(CMAKE_CURRENT_SOURCE_DIR STREQUAL CMAKE_SOURCE_DIR)
    set(NILCOMPILER_STANDALONE ON)
    project(nilcompiler VERSION "${NIL_VERSION_NUMERIC}" LANGUAGES C CXX)
endif()

include(GNUInstallDirs)
find_package(Threads REQUIRED)

option(NIL_ENABLE_LLVM "Enable the optional LLVM native backend" ON)
option(NIL_ENABLE_OPENSSL_TLS "Enable interpreter TLS on Linux using OpenSSL 3" OFF)
option(NIL_ENABLE_LIBSECRET_KEYRING "Enable interpreter desktop keyring on Linux using libsecret" OFF)
set(
    NIL_NATIVE_LINKER_DRIVER
    "${CMAKE_CXX_COMPILER}"
    CACHE STRING
    "Compiler driver used to link NIL native executables on non-Windows hosts"
)

set(NILCOMPILER_CORE_SOURCES
    src/analysis.cpp
    src/default_analyzer.cpp
    src/lexer.cpp
    src/annotation_arguments.cpp
    src/parser.cpp
    src/pattern_syntax.cpp
    # Matrix front end: a second surface over the same AST, type checker and
    # NIL generator. See matrix/docs/front-end-plan.md.
    src/matrix_lexer.cpp
    src/matrix_parser.cpp
    src/matrix_diagnostics.cpp
    src/matrix_hag_bridge.cpp
    # Binary Hivemind source shares the Ny/Matrix checker and generator.
    src/hive_binary.cpp
    src/hive_codec.cpp
    src/codegen.cpp
    src/vm.cpp
    src/live_program.cpp
    src/keyring_support.cpp
    src/preprocessor.cpp
    src/type_checker.cpp
    src/trait_members.cpp
    src/trait_default.cpp
    src/proof_check.cpp
    src/ownership_check.cpp
    src/effect_check.cpp
    src/owned_contract.cpp
    src/concurrency_contract.cpp
    src/nil_loader.cpp
    src/class_contract.cpp
    src/diagnostics.cpp
    src/context_extractor.cpp
    src/executable_context.cpp
)

# One desktop provider per platform: GTK on Linux, Win32 on Windows, and
# AppKit on macOS. All implement the same ui.v1 contract and
# share its toolkit-independent half through src/ui_runtime_shared.hpp, so
# exactly one of them is ever compiled into the runtime.
if(WIN32)
    set(NIL_UI_PROVIDER_SOURCE src/ui_runtime_win32.cpp)
    set(NIL_GAME_PLATFORM_SOURCE src/game_platform_win32.cpp)
elseif(APPLE)
    enable_language(OBJCXX)
    set(NIL_UI_PROVIDER_SOURCE src/ui_runtime_appkit.mm)
    set(NIL_GAME_PLATFORM_SOURCE src/game_platform_none.cpp)
    # ARC owns the toolkit objects the provider stores in its node table.
    set_source_files_properties(src/ui_runtime_appkit.mm PROPERTIES
        COMPILE_OPTIONS "-fobjc-arc")
else()
    set(NIL_UI_PROVIDER_SOURCE src/ui_runtime.cpp)
    set(NIL_GAME_PLATFORM_SOURCE src/game_platform_linux.cpp)
endif()

# Compile the runtime once as PIC so both the portable SDK shared library and
# the static companion use the same implementation and versioned C ABI.
add_library(nilruntime_objects OBJECT
    src/native_runtime.cpp
    src/memory_profile.cpp
    src/owned_runtime.cpp
    src/secure_file_io.cpp
    src/database_runtime.cpp
    src/webview_runtime.cpp
    src/display_runtime.cpp
    ${NIL_UI_PROVIDER_SOURCE}
    src/game_runtime.cpp
    src/game_vorbis.cpp
    ${NIL_GAME_PLATFORM_SOURCE}
    src/pattern_engine.cpp
    src/nildata.cpp
)
target_compile_features(nilruntime_objects PUBLIC cxx_std_17)
target_link_libraries(nilruntime_objects PUBLIC Threads::Threads ${CMAKE_DL_LIBS})
set_target_properties(nilruntime_objects PROPERTIES
    CXX_EXTENSIONS OFF
    POSITION_INDEPENDENT_CODE ON
)
target_include_directories(nilruntime_objects PRIVATE "${CMAKE_CURRENT_SOURCE_DIR}/src")

add_library(nilruntime STATIC $<TARGET_OBJECTS:nilruntime_objects>)
add_library(nilruntime_shared SHARED $<TARGET_OBJECTS:nilruntime_objects>)
foreach(nil_runtime_target IN ITEMS nilruntime nilruntime_shared)
    target_compile_features(${nil_runtime_target} PUBLIC cxx_std_17)
    target_link_libraries(${nil_runtime_target} PUBLIC Threads::Threads ${CMAKE_DL_LIBS})
    if(WIN32)
        # PostgreSQL's bounded socket wait and numeric-address validation use
        # Winsock; propagate it to static build-tree consumers as well as DLLs.
        # The Win32 desktop provider calls USER32 and GDI32 directly, unlike
        # the dynamically loaded GTK provider, so those travel the same way.
        target_link_libraries(${nil_runtime_target} PUBLIC ws2_32 user32 gdi32 advapi32)
    endif()
    if(APPLE)
        # The AppKit desktop provider calls Cocoa and CoreGraphics directly,
        # so both travel to every consumer of the runtime.
        target_link_libraries(${nil_runtime_target} PUBLIC "-framework Cocoa" "-framework CoreGraphics")
    endif()
    set_target_properties(${nil_runtime_target} PROPERTIES
        CXX_EXTENSIONS OFF
        OUTPUT_NAME nil
    )
endforeach()
# Keep nil.lib available for static linking on Windows. The DLL import library
# needs a distinct name because both runtime forms share the library directory.
set_target_properties(nilruntime_shared PROPERTIES
    ARCHIVE_OUTPUT_NAME nil_import
    WINDOWS_EXPORT_ALL_SYMBOLS ON
)

add_library(nilcompiler_core STATIC ${NILCOMPILER_CORE_SOURCES})
nil_apply_version(nilcompiler_core)

target_compile_features(nilcompiler_core PUBLIC cxx_std_17)
set_target_properties(nilcompiler_core PROPERTIES CXX_EXTENSIONS OFF)
target_link_libraries(nilcompiler_core PUBLIC nilruntime)

if(NIL_ENABLE_OPENSSL_TLS)
    if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux")
        message(FATAL_ERROR "NIL_ENABLE_OPENSSL_TLS is currently supported on Linux")
    endif()
    find_package(OpenSSL 3.0 REQUIRED COMPONENTS SSL)
    target_sources(nilcompiler_core PRIVATE src/net_tls.cpp)
    target_compile_definitions(nilcompiler_core PRIVATE NIL_ENABLE_OPENSSL_TLS)
    target_link_libraries(nilcompiler_core PRIVATE OpenSSL::SSL)
endif()

if(NIL_ENABLE_LIBSECRET_KEYRING)
    if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux")
        message(FATAL_ERROR "NIL_ENABLE_LIBSECRET_KEYRING is currently supported on Linux")
    endif()
    find_package(PkgConfig REQUIRED)
    pkg_check_modules(NIL_LIBSECRET REQUIRED IMPORTED_TARGET libsecret-1>=0.20)
    target_compile_definitions(nilcompiler_core PRIVATE NIL_ENABLE_LIBSECRET_KEYRING)
    target_link_libraries(nilcompiler_core PRIVATE PkgConfig::NIL_LIBSECRET)
endif()

# Only the compiler discharges properties. No generated program needs a
# solver. ON makes a missing dependency an error for release/CI builds.
set(NIL_ENABLE_PROOFS AUTO CACHE STRING "Compile-time property checker (AUTO, ON or OFF)")
set_property(CACHE NIL_ENABLE_PROOFS PROPERTY STRINGS AUTO ON OFF)
if(NOT NIL_ENABLE_PROOFS MATCHES "^(AUTO|ON|OFF)$")
    message(FATAL_ERROR "NIL_ENABLE_PROOFS must be AUTO, ON or OFF")
endif()
if(NOT NIL_ENABLE_PROOFS STREQUAL "OFF")
    find_path(NIL_Z3_INCLUDE_DIR z3++.h)
    find_library(NIL_Z3_LIBRARY NAMES z3 libz3)
    if(NIL_Z3_INCLUDE_DIR AND NIL_Z3_LIBRARY)
        target_compile_definitions(nilcompiler_core PRIVATE NIL_HAS_Z3=1)
        target_include_directories(nilcompiler_core SYSTEM PRIVATE "${NIL_Z3_INCLUDE_DIR}")
        target_link_libraries(nilcompiler_core PRIVATE "${NIL_Z3_LIBRARY}")
        set_property(TARGET nilcompiler_core PROPERTY NIL_HAS_PROOFS TRUE)
        message(STATUS "Compile-time property checker enabled with ${NIL_Z3_LIBRARY}")
    elseif(NIL_ENABLE_PROOFS STREQUAL "ON")
        message(FATAL_ERROR "NIL_ENABLE_PROOFS=ON requires the Z3 C++ headers and library")
    endif()
endif()

# These headers are currently internal build headers. Keep the source directory
# available to build-tree consumers without advertising a deleted install tree.
target_include_directories(nilcompiler_core
    PUBLIC
        "$<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/src>"
)

if(MSVC)
    target_compile_options(nilcompiler_core PRIVATE /permissive)
    target_compile_definitions(nilcompiler_core PRIVATE _CRT_SECURE_NO_WARNINGS)
endif()

if(NIL_ENABLE_LLVM)
    find_package(LLVM CONFIG QUIET)
    if(LLVM_FOUND)
        message(STATUS "Found LLVM ${LLVM_PACKAGE_VERSION}")
        message(STATUS "Using LLVMConfig.cmake in: ${LLVM_DIR}")

        if(WIN32)
            include("${CMAKE_CURRENT_LIST_DIR}/../cmake/NilLlvmDia.cmake")
            nil_relocate_llvm_dia()
        endif()

        target_sources(nilcompiler_core PRIVATE src/llvm_backend.cpp)
        target_include_directories(nilcompiler_core SYSTEM PRIVATE ${LLVM_INCLUDE_DIRS})

        # LLVM_DEFINITIONS contains command-line-style -D flags. Apply them to
        # llvm_backend.cpp alone - the only source that includes LLVM headers -
        # rather than to the whole core, let alone sibling projects.
        #
        # This is not just tidiness. On Windows LLVM_DEFINITIONS carries
        # -DUNICODE -D_UNICODE, and the Windows SDK declares the ANSI entry
        # point as the unsuffixed GetEnvironmentStrings, defining
        # GetEnvironmentStringsA as an alias only when UNICODE is NOT set.
        # Applying these flags core-wide therefore broke vm.cpp's environment
        # lookup purely as a side effect of enabling the LLVM backend.
        if(LLVM_DEFINITIONS)
            separate_arguments(
                NILCOMPILER_LLVM_DEFINITIONS
                NATIVE_COMMAND
                "${LLVM_DEFINITIONS}"
            )
            set_source_files_properties(
                src/llvm_backend.cpp
                PROPERTIES COMPILE_OPTIONS "${NILCOMPILER_LLVM_DEFINITIONS}"
            )
        endif()

        if("AArch64" IN_LIST LLVM_TARGETS_TO_BUILD)
            set(NIL_LLVM_CROSS_COMPONENTS AArch64)
            target_compile_definitions(nilcompiler_core PRIVATE NIL_LLVM_AARCH64=1)
        endif()
        llvm_map_components_to_libnames(
            NILCOMPILER_LLVM_LIBRARIES
            Core
            Support
            native
            ${NIL_LLVM_CROSS_COMPONENTS}
            OrcJIT
            ExecutionEngine
        )
        target_link_libraries(
            nilcompiler_core
            PUBLIC ${NILCOMPILER_LLVM_LIBRARIES}
        )
        target_compile_definitions(nilcompiler_core PUBLIC NY_HAS_LLVM=1)
    else()
        message(STATUS "LLVM not found - native codegen disabled")
    endif()
else()
    message(STATUS "LLVM native codegen disabled (NIL_ENABLE_LLVM=OFF)")
endif()

# The supported db2 boundary dynamically loads providers, so an installed static
# runtime does not embed build-machine library paths in native executables.
find_path(NILCOMPILER_SQLITE_INCLUDE_DIR sqlite3.h)
if(NILCOMPILER_SQLITE_INCLUDE_DIR)
    target_include_directories(nilruntime_objects PRIVATE "${NILCOMPILER_SQLITE_INCLUDE_DIR}")
    target_compile_definitions(nilruntime_objects PRIVATE NIL_DB_SQLITE=1)
endif()

# PostgreSQL headers enable the dynamically loaded db2 provider on each host.
# The old experimental VM-only db.* dispatcher is no longer compiled.
find_path(NILCOMPILER_POSTGRESQL_INCLUDE_DIR libpq-fe.h
    PATHS
        "C:/Program Files/PostgreSQL/18/include"
        "C:/Program Files/PostgreSQL/17/include"
        "C:/Program Files/PostgreSQL/16/include"
        /usr/include/postgresql
        /usr/local/include/postgresql
        /usr/include
)
if(NILCOMPILER_POSTGRESQL_INCLUDE_DIR)
    target_include_directories(nilruntime_objects PRIVATE "${NILCOMPILER_POSTGRESQL_INCLUDE_DIR}")
    target_compile_definitions(nilruntime_objects PRIVATE NIL_DB_POSTGRESQL=1)
endif()

add_executable(nilcompiler src/main.cpp)
if(APPLE)
    target_sources(nilcompiler PRIVATE src/compiler_module_fingerprint_darwin.cpp)
    set_source_files_properties(src/compiler_module_fingerprint_darwin.cpp PROPERTIES
        COMPILE_OPTIONS "-fblocks")
endif()
if(WIN32)
    target_sources(nilcompiler PRIVATE ../nillinker/process_runner.cpp)
    target_link_libraries(nilcompiler PRIVATE advapi32)
endif()
nil_apply_version(nilcompiler)
target_link_libraries(nilcompiler PRIVATE nilcompiler_core)
target_compile_features(nilcompiler PRIVATE cxx_std_17)
set_target_properties(nilcompiler PROPERTIES CXX_EXTENSIONS OFF)
if(BUILD_TESTING)
    add_executable(ny_preprocessor_identity_tests
        "${CMAKE_CURRENT_SOURCE_DIR}/../tests/preprocessor_identity_tests.cpp")
    target_link_libraries(ny_preprocessor_identity_tests PRIVATE nilcompiler_core)
    nil_apply_version(ny_preprocessor_identity_tests)
    add_test(NAME ny.preprocessor-identity COMMAND ny_preprocessor_identity_tests)
    set_tests_properties(ny.preprocessor-identity PROPERTIES LABELS "tools;release;rc" TIMEOUT 30)
    add_executable(ny_preprocessor_conditional_tests
        "${CMAKE_CURRENT_SOURCE_DIR}/../tests/preprocessor_conditional_tests.cpp")
    target_link_libraries(ny_preprocessor_conditional_tests PRIVATE nilcompiler_core)
    add_test(NAME ny.preprocessor-conditionals COMMAND ny_preprocessor_conditional_tests)
    set_tests_properties(ny.preprocessor-conditionals PROPERTIES LABELS "tools;parser" TIMEOUT 30)
    add_executable(nil_annotation_arguments_tests
        "${CMAKE_CURRENT_SOURCE_DIR}/../tests/annotation_arguments_tests.cpp")
    target_link_libraries(nil_annotation_arguments_tests PRIVATE nilcompiler_core)
    add_test(NAME nil.annotation-arguments COMMAND nil_annotation_arguments_tests)
    set_tests_properties(nil.annotation-arguments PROPERTIES LABELS "tools;parser" TIMEOUT 30)
endif()
target_compile_definitions(
    nilcompiler
    PRIVATE
        NIL_NATIVE_LINKER_DRIVER="${NIL_NATIVE_LINKER_DRIVER}"
        NY_NATIVE_INSTALL_LIBDIR="${CMAKE_INSTALL_LIBDIR}"
)

if(MSVC)
    target_compile_options(nilcompiler PRIVATE /permissive)
    target_compile_definitions(nilcompiler PRIVATE _CRT_SECURE_NO_WARNINGS)
endif()

# nilcompiler_core is an implementation detail shared by the in-tree tools.
# The static libnil companion is linked automatically into native programs.
# libnil.so (or the host shared-library equivalent) exposes the same C ABI for
# embedders. SDK staging places both beside the tools before package-sdk.py
# seals them under nillib/native; conventional installs use normal host paths.
install(TARGETS nilcompiler RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}")
if(CMAKE_INSTALL_BINDIR STREQUAL ".")
    install(TARGETS nilruntime ARCHIVE DESTINATION ".")
    install(TARGETS nilruntime_shared
        # The sealed SDK ships the static archive and shared runtime only.
        # Conventional Windows installs below retain the DLL import library.
        ARCHIVE DESTINATION "." EXCLUDE_FROM_ALL
        LIBRARY DESTINATION "."
        RUNTIME DESTINATION "."
    )
else()
    install(TARGETS nilruntime nilruntime_shared
        ARCHIVE DESTINATION "${CMAKE_INSTALL_LIBDIR}"
        LIBRARY DESTINATION "${CMAKE_INSTALL_LIBDIR}"
        RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}"
    )
endif()

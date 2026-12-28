cmake_minimum_required(VERSION 3.20)
include("${CMAKE_CURRENT_LIST_DIR}/../cmake/NilVersion.cmake")
if(CMAKE_SOURCE_DIR STREQUAL CMAKE_CURRENT_SOURCE_DIR)
    project(niltest VERSION "${NIL_VERSION_NUMERIC}" LANGUAGES CXX)
endif()
include(GNUInstallDirs)
add_executable(niltest main.cpp ../nilcompiler/src/nildata.cpp)
nil_apply_version(niltest)
target_compile_features(niltest PRIVATE cxx_std_17)
if(WIN32)
    target_link_libraries(niltest PRIVATE advapi32)
endif()
install(TARGETS niltest RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}")

if(BUILD_TESTING AND TARGET nilbuild AND TARGET nilcompiler AND TARGET nilinterpreter)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    add_test(NAME niltest.hivemind-project
        COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tests/hivemind_project.py"
            --tester $<TARGET_FILE:niltest>
            --builder $<TARGET_FILE:nilbuild>
            --compiler $<TARGET_FILE:nilcompiler>
            --interpreter $<TARGET_FILE:nilinterpreter>)
    set_tests_properties(niltest.hivemind-project PROPERTIES LABELS "hive;project;testing;routes" TIMEOUT 300)
endif()

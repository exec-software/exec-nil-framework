# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT

# Check actual build inputs. Verifying the complete checkout, including
# optional standalone tools and their versions, is a separate Git check.
function(nil_check_source_units root)
    set(required nilruntime-freestanding/freestanding_runtime.cpp nilstd/src)
    foreach(unit nilcompiler nilinterpreter nillsp nildebugger nilassembler
                 nillinker nilbuild niltest aperture nilprofile)
        list(APPEND required "${unit}/CMakeLists.txt")
    endforeach()
    if(NIL_BUILD_EXPERIMENTAL_TOOLS)
        list(APPEND required nilschema/CMakeLists.txt nilagent/CMakeLists.txt)
    endif()
    set(missing "")
    foreach(path IN LISTS required)
        if(NOT EXISTS "${root}/${path}")
            list(APPEND missing "${path}")
        endif()
    endforeach()
    if(missing)
        list(JOIN missing ", " names)
        message(FATAL_ERROR
            "Missing NIL source inputs: ${names}.\n"
            "From the framework checkout run:\n"
            "  git submodule update --init --recursive\n"
            "For a new checkout use git clone --recurse-submodules.")
    endif()
endfunction()

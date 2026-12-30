include_guard(GLOBAL)

function(nil_configure_native_yaml_link target)
    if(NOT NIL_ENABLE_LIBYAML)
        return()
    endif()

    # Native tools' custom link commands do not inherit target link
    # dependencies from CMake. Pass the same library selected for libnil.
    string(REPLACE "\\" "\\\\" nil_native_yaml_library "${NIL_LIBYAML_LIBRARY}")
    string(REPLACE "\"" "\\\"" nil_native_yaml_library "${nil_native_yaml_library}")
    string(REPLACE "\n" "\\n" nil_native_yaml_library "${nil_native_yaml_library}")
    string(REPLACE "\r" "\\r" nil_native_yaml_library "${nil_native_yaml_library}")
    target_compile_definitions(${target} PRIVATE "NIL_NATIVE_YAML_LIBRARY=\"${nil_native_yaml_library}\"")
endfunction()

include_guard(GLOBAL)

# SDK staging and validation both require a single LICENSE at the root.
# Keep the notices with the compiler sources in the independent source unit.
function(nil_install_sdk_license)
    set(root "${CMAKE_CURRENT_FUNCTION_LIST_DIR}/..")
    set(notices "${root}/LICENSE" "${root}/nilcompiler/third_party/unicode/LICENSE")
    if(NIL_ENABLE_QR_PNG)
        list(APPEND notices "${root}/nilcompiler/third_party/qrcodegen/LICENSE")
    endif()

    set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS ${notices})
    set(license "")
    foreach(notice IN LISTS notices)
        file(READ "${notice}" text)
        string(APPEND license "${text}\n")
    endforeach()
    set(output "${CMAKE_CURRENT_BINARY_DIR}/generated/sdk/LICENSE")
    file(CONFIGURE OUTPUT "${output}" CONTENT "@license@" @ONLY NEWLINE_STYLE UNIX)
    install(FILES "${output}" DESTINATION ".")
endfunction()

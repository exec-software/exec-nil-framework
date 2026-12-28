// Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
// SPDX-License-Identifier: MIT

// A normal interpreter bundle consumes leading switches, including --help.
// Feed argv directly to the SDK's Ny program so it owns the compiler CLI.
#include "standard_streams.hpp"
#include "nil_loader.hpp"
#include "nil_version.hpp"

#include <exception>
#include <iostream>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

static constexpr unsigned char program[] = {
#include "nilcc_program.inc"
};

int main(int argc, char **argv) {
    ny::use_untranslated_standard_streams();
    if (argc == 2 && std::string(argv[1]) == "--version") {
        std::cout << "nilcc " << NIL_VERSION << '\n';
        return 0;
    }
    try {
        std::istringstream input(std::string(reinterpret_cast<const char *>(program), sizeof program));
        std::unordered_map<std::string, ny::Value> constants;
        auto instructions = ny::parseBinaryProgram(input, constants);
        ny::VM vm;
        vm.setStrictBounds(true);
        vm.setProcessExitTrapping(true);
        vm.setArgs(std::vector<std::string>(argv + 1, argv + argc));
        vm.loadProgram(instructions, constants);
        vm.execute();
        return vm.getRequestedExitCode().value_or(static_cast<int>(vm.getProgramExitCode()));
    } catch (const std::exception &error) {
        std::cerr << "nilcc: " << error.what() << '\n';
        return 1;
    }
}

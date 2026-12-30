// Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
// SPDX-License-Identifier: MIT

// A normal interpreter bundle consumes leading switches, including --help.
// Feed argv directly to the SDK's Ny program so it owns the compiler CLI.
#include "standard_streams.hpp"
#include "nil_loader.hpp"
#include "nil_version.hpp"
#include "atomic_file_replace.hpp"
#include "private_directory.hpp"

#include <algorithm>
#include <exception>
#include <filesystem>
#include <iostream>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

static constexpr unsigned char program[] = {
#include "nilcc_program.inc"
};

namespace fs = std::filesystem;

// The Ny driver requires explicit output for file-producing phases.
// Keep Clang away from the previous output, even on a failed compile.
struct Output {
    fs::path directory, staged, destination;

    void prepare(std::vector<std::string> &args, const char *option) {
        if (args.size() < 4 || (args[0] != "cc" && args[0] != "c++") ||
            args[1] != "--freestanding") return;
        auto flag = std::find(args.begin() + 2, args.end(), option);
        if (flag == args.end() || ++flag == args.end() || flag->empty() ||
            flag->front() == '-' || flag->front() == '@') return;
        destination = *flag;
        const auto status = fs::symlink_status(destination);
        if (fs::exists(status)) {
            if (!fs::is_regular_file(status))
                throw std::invalid_argument("expected a regular output file");
            // Check identity before substituting the staging path. This also
            // covers different spellings, hard links and symlinked inputs.
            for (auto it = args.begin() + 2; it != args.end(); ++it) {
                if (*it == "-o" || *it == "-I" || *it == "-isystem" || *it == "-D" || *it == "-U" ||
                    *it == "-MF" || *it == "-MT" || *it == "-MQ") {
                    if (++it == args.end()) break;
                } else if (!it->empty() && it->front() != '-' && fs::exists(*it) &&
                           fs::equivalent(*it, destination)) {
                    throw std::invalid_argument("input and output must differ");
                }
            }
        }
        auto parent = fs::absolute(destination).parent_path();
        if (!fs::is_directory(parent)) throw std::invalid_argument("missing output directory");
        directory = nil::detail::create_private_directory(parent, ".nilcc-");
        staged = directory / "output";
        *flag = staged.string();
    }

    void check() const {
        if (!directory.empty() && !fs::is_regular_file(fs::symlink_status(staged)))
            throw std::runtime_error("compiler produced no regular output");
    }

    void publish() const {
        if (directory.empty()) return;
        std::error_code error;
        if (!nil::detail::replace_output_file(staged, destination, error))
            throw fs::filesystem_error("cannot publish output", destination, error);
    }

    ~Output() {
        if (directory.empty()) return;
        std::error_code ignored;
        fs::remove(staged, ignored);
        fs::remove(directory, ignored);
    }
};

int main(int argc, char **argv) {
    ny::use_untranslated_standard_streams();
    if (argc == 2 && std::string(argv[1]) == "--version") {
        std::cout << "nilcc " << NIL_VERSION << '\n';
        return 0;
    }
    try {
        std::vector<std::string> args(argv + 1, argv + argc);
        Output output, dependencies;
        output.prepare(args, "-o");
        dependencies.prepare(args, "-MF");
        if (!output.directory.empty() && !dependencies.directory.empty()) {
            const auto &file = output.destination;
            const auto &dep = dependencies.destination;
            if (fs::weakly_canonical(fs::absolute(file)) == fs::weakly_canonical(fs::absolute(dep)) ||
                (fs::exists(file) && fs::exists(dep) && fs::equivalent(file, dep)))
                throw std::invalid_argument("object and dependency outputs must differ");
            // Clang would otherwise name the private staging file in the rule.
            if (std::none_of(args.begin() + 2, args.end(), [](const auto &arg) {
                    return arg == "-MT" || arg == "-MQ";
                })) {
                args.emplace_back("-MQ");
                args.push_back(file.string());
            }
        }
        std::istringstream input(std::string(reinterpret_cast<const char *>(program), sizeof program));
        std::unordered_map<std::string, ny::Value> constants;
        auto instructions = ny::parseBinaryProgram(input, constants);
        ny::VM vm;
        vm.setStrictBounds(true);
        vm.setProcessExitTrapping(true);
        vm.setArgs(args);
        vm.loadProgram(instructions, constants);
        vm.execute();
        const int code = vm.getRequestedExitCode().value_or(static_cast<int>(vm.getProgramExitCode()));
        if (code == 0) {
            output.check();
            dependencies.check();
            dependencies.publish();
            output.publish();
        }
        return code;
    } catch (const std::invalid_argument &error) {
        std::cerr << "nilcc: " << error.what() << '\n';
        return 2;
    } catch (const std::exception &error) {
        std::cerr << "nilcc: " << error.what() << '\n';
        return 1;
    }
}

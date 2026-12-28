// Keep the NIL VM worker native. The isolated SDK frontend resolves graph
// identities with the same assembler and Python API used by the debugger.
#include "../common/standard_streams.hpp"
#include "../common/tool_discovery.hpp"
#include "../nilbuild/process.hpp"
#include "nil_version.hpp"

#include <filesystem>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

int capture(int argc, char **argv, bool timing);

int main(int argc, char **argv) try {
  ny::use_untranslated_standard_streams();
  if (argc == 2 && std::string(argv[1]) == "--version") {
    std::cout << "nilprofile " << NIL_VERSION << '\n';
    return 0;
  }
  if (argc > 1) {
    const std::string mode = argv[1];
    if (mode == "--capture" || mode == "--capture-counts")
      return capture(argc, argv, mode == "--capture");
  }

  namespace fs = std::filesystem;
  const auto cwd = fs::current_path();
  const auto self = fs::canonical(nil::detail::running_executable_path(argv[0], cwd));
  const auto bin = self.parent_path();
  auto library = bin / "hive.zip";
  if (!fs::is_regular_file(library)) {
    // CMake's bin/ layout and multi-configuration bin/<configuration>/.
    if (bin.filename() == "bin")
      library = bin.parent_path() / "hive.zip";
    else if (bin.parent_path().filename() == "bin")
      library = bin.parent_path().parent_path() / "hive.zip";
  }
  if (!fs::is_regular_file(library))
    throw std::runtime_error("cannot find the SDK's hive.zip beside nilprofile");
  auto python = nil::detail::executable_on_path("python3", cwd);
#ifdef _WIN32
  if (!python) python = nil::detail::executable_on_path("python", cwd);
#endif
  if (!python)
    throw std::runtime_error("Python 3 is required on PATH for graph reports");
  std::vector<std::string> command{
      python->u8string(), "-I", "-S", "-B", "-X", "utf8", "-c",
      "import sys; sys.path.insert(0,sys.argv.pop(1)); sys.argv.pop(0); "
      "from hive.profile import main; sys.exit(main(profiler=sys.argv[0]))",
      library.u8string(), self.u8string()};
  for (int i = 1; i < argc; ++i) command.emplace_back(argv[i]);
  return nilbuild::run_program(command, cwd);
} catch (const std::exception &error) {
  std::cerr << "nilprofile: " << error.what() << '\n';
  return 2;
}

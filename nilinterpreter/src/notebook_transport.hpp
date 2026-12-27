#ifndef NIL_INTERPRETER_NOTEBOOK_TRANSPORT_HPP
#define NIL_INTERPRETER_NOTEBOOK_TRANSPORT_HPP

#include "notebook_session.hpp"
#include "../../common/strict_json.hpp"
#include <cstdint>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <streambuf>
#include <string>
#include <string_view>
#include <vector>

// NBS1 is a private, sequential pipe between one notebook kernel and one
// interpreter. A malformed frame or lost output ends the session. Never attempt
// to resynchronize by looking for a magic string inside arbitrary program data.
namespace ny_notebook {
constexpr std::uint32_t mib = 1024 * 1024;

inline void read_exact(char *buffer, std::uint32_t size) {
  if (!std::cin.read(buffer, size))
    throw std::runtime_error("Truncated notebook request");
}

inline std::uint32_t read_u32() {
  unsigned char bytes[4];
  read_exact(reinterpret_cast<char *>(bytes), 4);
  std::uint32_t result = 0;
  for (unsigned i = 0; i < 4; ++i)
    result |= static_cast<std::uint32_t>(bytes[i]) << (i * 8);
  return result;
}

inline void write_u32(std::uint32_t value) {
  for (unsigned i = 0; i < 4; ++i)
    std::cout.put(static_cast<char>((value >> (i * 8)) & 0xff));
}

struct Request {
  std::string module;
  std::vector<std::string> args;
};

inline Request read_request() {
  char magic[4];
  read_exact(magic, 4);
  if (std::string(magic, 4) != "NBS1")
    throw std::runtime_error("Invalid notebook frame magic");
  const auto size = read_u32();
  const auto count = read_u32();
  if (!size || size > 32 * mib || count > 4096)
    throw std::runtime_error("Invalid notebook module size or argument count");

  Request request;
  request.args.reserve(count);
  auto remaining = mib;
  for (std::uint32_t i = 0; i < count; ++i) {
    const auto n = read_u32();
    if (n > remaining)
      throw std::runtime_error("Notebook arguments exceed 1 MiB");
    remaining -= n;
    auto &arg = request.args.emplace_back(n, '\0');
    read_exact(arg.data(), n);
    if (arg.find('\0') != std::string::npos)
      throw std::runtime_error("NUL in notebook argument");
    try {
      nil::detail::valid_utf8(arg);
    } catch (const std::runtime_error &) {
      throw std::runtime_error("Invalid UTF-8 in notebook argument");
    }
  }
  request.module.resize(size);
  read_exact(request.module.data(), size);
  return request;
}

// Enforce the limit while the program is writing, including single-character
// insertions and bulk writes. A failed stream cannot hide an overflow.
class Capture final : public std::streambuf {
public:
  std::string bytes;
  bool exceeded = false;

private:
  std::streamsize xsputn(const char *data, std::streamsize n) override {
    if (n <= 0)
      return 0;
    if (n > static_cast<std::streamsize>(mib - bytes.size())) {
      exceeded = true;
      return 0;
    }
    bytes.append(data, static_cast<std::size_t>(n));
    return n;
  }

  int_type overflow(int_type ch) override {
    if (traits_type::eq_int_type(ch, traits_type::eof()))
      return traits_type::not_eof(ch);
    const char byte = traits_type::to_char_type(ch);
    return xsputn(&byte, 1) == 1 ? ch : traits_type::eof();
  }
};

class Redirect {
  std::ios &stream_;
  std::streambuf *original_;
public:
  Redirect(std::ios &stream, std::streambuf *buffer)
      : stream_(stream), original_(stream.rdbuf(buffer)) {}
  Redirect(const Redirect &) = delete;
  Redirect &operator=(const Redirect &) = delete;
  ~Redirect() { stream_.rdbuf(original_); }
};

inline bool respond(std::uint32_t status, std::string_view out,
                    std::string_view err) {
  if (err.size() > mib)
    err = "Notebook diagnostic exceeds 1 MiB\n";
  std::cout.write("NBS1", 4);
  write_u32(status);
  write_u32(static_cast<std::uint32_t>(out.size()));
  write_u32(static_cast<std::uint32_t>(err.size()));
  if (!out.empty())
    std::cout.write(out.data(), static_cast<std::streamsize>(out.size()));
  if (!err.empty())
    std::cout.write(err.data(), static_cast<std::streamsize>(err.size()));
  return static_cast<bool>(std::cout.flush());
}

inline int run_cell(ny::NotebookSession &session, const Request &request) {
  Capture out, err;
  int status = 0;
  {
    // Keep the protocol pipes private even for code using standard C++ streams
    // directly. Restore all three buffers before writing a response.
    std::istringstream input;
    std::ostream output(&out);
    output.exceptions(std::ios::badbit);
    Redirect in_pipe(std::cin, input.rdbuf());
    Redirect out_pipe(std::cout, &out);
    Redirect diagnostics(std::cerr, &err);
    try {
      session.run(request.module, request.args, input, output);
    } catch (const std::exception &e) {
      status = 1;
      if (!err.bytes.empty() && err.bytes.back() != '\n')
        std::cerr << '\n';
      std::cerr << e.what() << '\n';
    }
  }
  if (out.exceeded || err.exceeded) {
    respond(2, {}, "Notebook output exceeded the 1 MiB per-stream limit\n");
    return 2;
  }
  return respond(status, out.bytes, err.bytes) ? 0 : 2;
}
} // namespace ny_notebook

inline int run_notebook_transport() {
  try {
    ny::NotebookSession session;
    while (std::cin.peek() != std::char_traits<char>::eof()) {
      if (ny_notebook::run_cell(session, ny_notebook::read_request()) != 0)
        return 2;
    }
    return std::cin.eof() && !std::cin.bad() ? 0 : 2;
  } catch (const std::exception &e) {
    ny_notebook::respond(2, {}, e.what());
    return 2;
  }
}

#endif // NIL_INTERPRETER_NOTEBOOK_TRANSPORT_HPP

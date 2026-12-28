# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT
"""Check the experimental HTTP server's address policy without opening sockets."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
# The real provider parses the address. GNU ld redirects the socket lifecycle
# to these test functions so no test can bind or listen on a real interface.
DRIVER = r"""
#include <arpa/inet.h>
#include <cassert>
#include <cerrno>
#include <cstdint>
#include <string>

extern "C" int64_t ml_http_server_create(const char*, int64_t, int64_t);
extern "C" const char* ml_http_server_error();
extern "C" void ml_http_server_free(int64_t);

static int opened, bound, listening, closed;
static bool refuse_bind;
static sockaddr_in selected;
extern "C" int __wrap_socket(int family, int type, int) {
    assert(family == AF_INET && type == SOCK_STREAM);
    ++opened;
    return 71;
}
extern "C" int __wrap_setsockopt(int, int, int, const void*, socklen_t) { return 0; }
extern "C" int __wrap_bind(int fd, const sockaddr* addr, socklen_t length) {
    assert(fd == 71 && length == sizeof(selected));
    selected = *reinterpret_cast<const sockaddr_in*>(addr);
    ++bound;
    if (refuse_bind) { errno = EADDRNOTAVAIL; return -1; }
    return 0;
}
extern "C" int __wrap_listen(int fd, int) { assert(fd == 71); ++listening; return 0; }
extern "C" int __wrap_close(int fd) { assert(fd == 71); ++closed; return 0; }

static void expect(const char* host, uint32_t expected) {
    const auto handle = ml_http_server_create(host, 8080, 8);
    assert(handle > 0);
    assert(selected.sin_family == AF_INET && ntohs(selected.sin_port) == 8080);
    assert(ntohl(selected.sin_addr.s_addr) == expected);
    ml_http_server_free(handle);
}

int main() {
    for (const char* invalid : {"", "invalid", "127.0.0", "127.0.0.1:8080", "256.0.0.1", "::1"}) {
        assert(ml_http_server_create(invalid, 8080, 8) == -1);
        assert(std::string(ml_http_server_error()).find("IPv4") != std::string::npos);
        assert(opened == 0 && bound == 0 && listening == 0);
    }
    expect(nullptr, INADDR_LOOPBACK);
    expect("127.0.0.2", 0x7f000002);
    expect("0.0.0.0", INADDR_ANY);
    assert(opened == 3 && bound == 3 && listening == 3 && closed == 3);
    refuse_bind = true;
    assert(ml_http_server_create("127.0.0.1", 8080, 8) == -1);
    assert(std::string(ml_http_server_error()).find("bind() failed") != std::string::npos);
    assert(opened == 4 && bound == 4 && listening == 3 && closed == 4);
}
"""


class HttpServerHostTests(unittest.TestCase):
    def test_ny_default(self):
        source = (ROOT / "experimental/net/http_server/server.ny").read_text(encoding="utf-8")
        default = source.split("pub fn default()", 1)[1].split("end fn", 1)[0]
        self.assertIn('host: "127.0.0.1"', default)
        self.assertIn("let mut c = server_config.default()", source)
        self.assertIn("config: server_config.default()", source)

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires Linux with GNU ld --wrap")
    def test_native_selection(self):
        with tempfile.TemporaryDirectory(prefix="nil-http-host-") as directory:
            binary = Path(directory) / "check"
            wrapped = ("socket", "setsockopt", "bind", "listen", "close")
            subprocess.run(
                ["c++", "-std=c++17", "-pthread", str(ROOT / "native/net/http_server/http_parse.cpp"),
                 *(f"-Wl,--wrap={name}" for name in wrapped), "-x", "c++", "-", "-o", str(binary)],
                input=DRIVER, text=True, check=True, timeout=60,
            )
            subprocess.run([str(binary)], check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()

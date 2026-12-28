# Copyright (C) 2008 - 2026 Execute Software. All rights reserved.
# SPDX-License-Identifier: MIT

# Keep the SDK executable self-contained on each host, including Windows.
file(READ "${DIRECTORY}/nilcc.nil" bytecode HEX)
string(REGEX REPLACE "(..)" "0x\\1,\n" bytes "${bytecode}")
file(WRITE "${DIRECTORY}/nilcc_program.inc" "${bytes}")

@pragma once
# =============================================================================
# nil.std.nilmarkup - documents that are read, never run
# =============================================================================
# NIL-0037's notation. Prose keeps Markdown's inline spelling; everything
# Markdown lacks is a named block whose body is NILData fields. Nothing in
# this package executes anything: a `run` block declares code, and a `result`
# records the hash of the source it came from, so recorded output rots
# visibly instead of silently.
#
# Not to be confused with nil.std.markup, which is the escaping and rendering
# behind the `begin markup` literal (NIL-0027). That one is about emitting
# safe markup; this one is about reading documents.

package nil.std.nilmarkup

import nil.std.nilmarkup.nilmarkup

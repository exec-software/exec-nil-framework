@pragma once
# The prelude is opt-in. Use "import prelude" in Ny or "read prelude" in
# Matrix to bring the public names from nil.std.core into the current module.
# Import individual core pages directly when a smaller dependency is enough.
module prelude

pub use nil.std.core

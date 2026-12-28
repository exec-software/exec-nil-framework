"""IPython bindings. User arguments are data, never shell fragments."""

import keyword

from IPython.core.error import UsageError
from IPython.core.magic import Magics, cell_magic, line_magic, magics_class
from IPython.core.magic_arguments import argument, magic_arguments, parse_argstring

from .runner import CellError, Runner


def options(method):
    method = argument("--out", metavar="NAME", help="Save stdout as a Python string.")(method)
    method = argument("--args", metavar="NAME", help="Read arguments from a Python list of strings.")(method)
    if method.__name__ != "nil":
        method = argument("--fresh", action="store_true", help="Run independently of live bindings.")(method)
        method = argument("--program", action="store_true", help="Compile a complete file.")(method)
        method = argument("--define", metavar="NAME", help="Remember a named declaration block.")(method)
    return magic_arguments()(method)


class NotebookError(RuntimeError):
    """An actual Jupyter error output with the tool's original diagnostic."""

    def _render_traceback_(self):
        return [str(self)]


@magics_class
class NILMagics(Magics):
    def __init__(self, shell):
        super().__init__(shell)
        self.runner = Runner()

    def _run(self, method, line, cell):
        try:
            opts = parse_argstring(method, line)
        except UsageError as exc:
            raise NotebookError(str(exc)) from None
        define = getattr(opts, "define", None)
        program = getattr(opts, "program", False)
        if define is not None and (program or opts.args or opts.out):
            raise NotebookError("--define cannot be combined with --program, --args or --out")
        for name in (opts.args, opts.out):
            if name is not None and (not name.isidentifier() or keyword.iskeyword(name)):
                raise NotebookError("Use a Python variable name with --args and --out")
        argv = None
        if opts.args:
            argv = self.shell.user_ns.get(opts.args)
            if not isinstance(argv, (list, tuple)) or not all(isinstance(v, str) for v in argv):
                raise NotebookError(f"{opts.args} must be a Python list or tuple of strings")
            argv = list(argv)
        try:
            output = self.runner.run(method.__name__, cell, define=define, program=program,
                                     fresh=getattr(opts, "fresh", False), args=argv)
        except CellError as exc:
            raise NotebookError(str(exc)) from None
        if opts.out:
            self.shell.user_ns[opts.out] = output
        elif output:
            print(output, end="")

    @cell_magic
    @options
    def ny(self, line, cell):
        """Run Ny statements, a named declaration block or a complete program."""
        self._run(self.ny, line, cell)

    @cell_magic
    @options
    def matrix(self, line, cell):
        """Run Matrix statements, a named declaration block or a complete program."""
        self._run(self.matrix, line, cell)

    @cell_magic
    @options
    def nil(self, line, cell):
        """Interpret a complete textual NIL module."""
        self._run(self.nil, line, cell)

    @line_magic
    def nil_reset(self, line):
        """Clear one language's values and definitions, or both. Keep Python state."""
        try:
            self.runner.reset(line.strip() or None)
        except CellError as exc:
            raise NotebookError(str(exc)) from None

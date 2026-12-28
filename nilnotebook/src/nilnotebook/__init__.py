"""Mixed NIL and Python notebooks, using the standard Jupyter protocol."""


def load_ipython_extension(ipython):
    """Enable the NIL cell magics in an existing IPython session."""
    from .magics import NILMagics

    ipython.register_magics(NILMagics)

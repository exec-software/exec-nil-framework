"""The installed kernelspec starts a normal IPython kernel with NIL magics."""

from ipykernel.kernelapp import IPKernelApp

from . import load_ipython_extension


def main():
    app = IPKernelApp.instance()
    app.initialize()
    load_ipython_extension(app.shell)
    app.start()


if __name__ == "__main__":
    main()

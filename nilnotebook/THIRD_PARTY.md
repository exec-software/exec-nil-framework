# nilnotebook dependencies

- [JupyterLab](https://github.com/jupyterlab/jupyterlab), [IPython](https://github.com/ipython/ipython)
  and [ipykernel](https://github.com/ipython/ipykernel) provide the application
  and Python runtime under the BSD 3-Clause license.
- The browser extension uses JupyterLab components and [Lumino](https://github.com/jupyterlab/lumino)
  under BSD 3-Clause licenses. The built extension includes the builder's
  third-party license inventory in its static assets.
- [Hatchling](https://github.com/pypa/hatch) (MIT) and
  [Jupyter Builder](https://github.com/jupyterlab/jupyter-builder) (BSD 3-Clause)
  build the Python wheel and frontend. The npm lockfile records the frontend
  dependency versions and integrity hashes.
- Tests use [pytest](https://github.com/pytest-dev/pytest) (MIT),
  [nbformat](https://github.com/jupyter/nbformat) and
  [nbclient](https://github.com/jupyter/nbclient) (BSD 3-Clause).

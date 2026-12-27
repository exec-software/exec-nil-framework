"""Real kernel messages, cross-language state and saved .ipynb output."""

import os
import shutil
from unittest.mock import Mock

import nbformat
from nbclient import NotebookClient
import pytest

from nilnotebook.__main__ import copy_demo, main


def test_demo_never_overwrites_notes(tmp_path):
    note = tmp_path / "First experiment.ipynb"
    note.write_text("untouched", encoding="utf-8")
    with pytest.raises(FileExistsError):
        copy_demo(tmp_path)
    assert list(tmp_path.iterdir()) == [note]
    assert note.read_text(encoding="utf-8") == "untouched"


def test_cli_refuses_invalid_sdk_before_creating_files(tmp_path):
    with pytest.raises(SystemExit) as error:
        main(["--sdk", str(tmp_path), "--demo", str(tmp_path / "tutorial")])
    assert error.value.code == 2
    assert not any(tmp_path.iterdir())


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_cli_refuses_non_executable_sdk(tmp_path):
    for name in ("nilcompiler", "nilinterpreter"):
        (tmp_path / name).touch(mode=0o600)
    with pytest.raises(SystemExit) as error:
        main(["--sdk", str(tmp_path), "--demo", str(tmp_path / "tutorial")])
    assert error.value.code == 2
    assert not (tmp_path / "tutorial").exists()


def test_launcher_resolves_relative_sdk_and_disables_discovery(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NIL_SDK", "kit")
    sdk = tmp_path / "kit"
    sdk.mkdir()
    for name in ("nilcompiler", "nilinterpreter"):
        (sdk / (name + ".exe" if os.name == "nt" else name)).touch(mode=0o755)
    launch = Mock(return_value=0)
    if os.name == "nt":
        monkeypatch.setattr("nilnotebook.__main__.subprocess.call", launch)
    else:
        monkeypatch.setattr("nilnotebook.__main__.os.execve", lambda _, cmd, env: launch(cmd, env=env))
    main(["--no-browser", "--demo", "tutorial"])
    assert launch.call_args.kwargs["env"]["NIL_SDK"] == str(sdk)
    cmd = launch.call_args.args[0]
    assert "--LanguageServerManager.autodetect=False" in cmd
    assert "--ServerApp.ip=127.0.0.1" in cmd
    assert "--LabApp.default_url=/lab/tree/First%20experiment.ipynb" in cmd


requires_sdk = pytest.mark.skipif(
    not os.getenv("NIL_SDK") and not shutil.which("nilcompiler"), reason="NIL SDK required"
)


def execute(notebook, cwd, *, allow_errors=False):
    # Resolve the installed kernelspec instead of importing the runner directly.
    client = NotebookClient(notebook, kernel_name="nilnotebook", timeout=65,
                            allow_errors=allow_errors,
                            resources={"metadata": {"path": str(cwd)}})
    return client.execute()


@requires_sdk
def test_tutorial_runs_and_reopens(tmp_path):
    copy_demo(tmp_path)
    path = tmp_path / "First experiment.ipynb"
    doc = nbformat.read(path, as_version=4)
    assert doc.metadata.kernelspec.name == "nilnotebook"
    assert all(not c.get("outputs") for c in doc.cells)
    execute(doc, tmp_path)
    nbformat.write(doc, path)
    saved = nbformat.read(path, as_version=4)
    nbformat.validate(saved)
    assert len([c for c in saved.cells if c.get("execution_count")]) == 5
    assert any("16 MiB" in output.get("data", {}).get("text/html", "")
               for cell in saved.cells for output in cell.get("outputs", []))


@requires_sdk
def test_live_objects_and_repeated_cells(tmp_path):
    copy_demo(tmp_path)
    doc = nbformat.read(tmp_path / "Live objects.ipynb", as_version=4)
    nbformat.validate(doc)
    client = NotebookClient(doc, kernel_name="nilnotebook", timeout=65,
                            resources={"metadata": {"path": str(tmp_path)}})
    with client.setup_kernel():
        for i, cell in enumerate(doc.cells):
            client.execute_cell(cell, i)
        cells = {cell.id: i for i, cell in enumerate(doc.cells)}
        assert doc.cells[cells["advance"]].outputs[0].text == "11\n2\n"
        assert "11 frames remaining" in doc.cells[cells["result"]].outputs[0].text
        for name in ("advance", "count", "result"):
            client.execute_cell(doc.cells[cells[name]], cells[name])
        assert doc.cells[cells["advance"]].outputs[0].text == "10\n3\n"
        assert "10 frames remaining" in doc.cells[cells["result"]].outputs[0].text


@requires_sdk
def test_kernel_rolls_back_failed_cells_and_resets_one_language(tmp_path):
    sources = [
        "%%ny\nlet saved: array<i32> = [7]",
        "%%matrix\nvalue saved as number is 19",
        "%%ny\nsaved[0] = 15\nprintln(saved[20])",
        "%%ny --out old\nprintln(saved[0])",
        "%%ny --fresh\nprintln(12)",
        "%nil_reset ny",
        "%%ny\nprintln(saved[0])",
        "%%matrix --out second\nsay saved",
        "print(int(old) + int(second))",
    ]
    nb = nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell(src) for src in sources])
    outputs = [cell.outputs for cell in execute(nb, tmp_path, allow_errors=True).cells]
    assert [i for i, rows in enumerate(outputs) if any(r.output_type == "error" for r in rows)] == [2, 6]
    assert "out of bounds" in outputs[2][-1].evalue
    assert outputs[4][0].text == "12\n"
    assert "saved" in outputs[6][-1].evalue
    assert outputs[8][0].text == "26\n"


@requires_sdk
def test_kernel_state_errors_and_raw_nil(tmp_path):
    code = [
        'args = ["hello world"]\nprevious = "unchanged"',
        '%%ny --define sys\nimport nil.std.system.std_sys',
        '%%ny --args args --out result\nprintln(nil::std::system::arg(0))',
        '%%matrix --out other\nsay 6 times 7',
        '%%nil\nmodule demo\nfunction main -> i32:\n    PUSH_CONST 9\n    CALL println 1\n    PUSH_CONST 0\n    RET\nend function',
        '%%ny --out previous\nlet invalid: i32 = "bad"',
        '%%matrix --args missing\nsay 1',
        '%nil_reset',
        'assert result == "hello world\\n" and other == "42\\n"\nprint(previous)',
    ]
    nb = nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell(src) for src in code])
    outputs = [cell.outputs for cell in execute(nb, tmp_path, allow_errors=True).cells]
    assert outputs[4][0].text == "9\n"
    assert outputs[5][-1].output_type == "error" and "nilcompiler" in outputs[5][-1].evalue
    assert outputs[6][-1].output_type == "error" and "missing" in outputs[6][-1].evalue
    assert [i for i, rows in enumerate(outputs) if any(r.output_type == "error" for r in rows)] == [5, 6]
    assert outputs[-1][0].text == "unchanged\n"

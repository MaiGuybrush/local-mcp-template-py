"""What the builder refuses before it builds anything."""

import pytest

from local_mcp_core.build import build_version


@pytest.mark.parametrize("requires", ["==3.99.*", ">=3.12"], ids=["unknown", "not-pinned"])
def test_the_python_of_a_package_comes_from_requires_python(project, tmp_path, requires):
    pyproject = project / "pyproject.toml"
    text = pyproject.read_text("utf-8")
    line = f'[project]\nrequires-python = "{requires}"'
    pyproject.write_text(text.replace("[project]", line), "utf-8")

    # Says what it was given and what it can package.
    with pytest.raises(ValueError, match=rf"{requires[2:5]}.*==3\.12\.\*"):
        build_version(project, tmp_path / "versions")

    assert not (tmp_path / "versions").exists()

import pytest

from pyodidarian import engine


@pytest.mark.network
def test_real_default_runtime_and_lock() -> None:
    v = engine.default_version()
    lock = engine.load_lock(v)
    assert lock.info["python"] == v.python
    directory = engine.ensure_runtime(v)
    assert engine.runtime_complete(v)
    assert (directory / "pyodide.asm.wasm").stat().st_size > 1_000_000

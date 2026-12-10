"""Three concurrent writers must not lose entries; readers never see partial JSON."""
import json
import multiprocessing as mp
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from index_store import OperatorIndex

WRITERS = 3
PER_WRITER = 25


def _writer(path: str, wid: int) -> None:
    index = OperatorIndex(pathlib.Path(path))
    for i in range(PER_WRITER):
        key = f"w{wid}_{i:02d}"
        index.update(lambda data, k=key: data.__setitem__(k, {"case": k}))


def _reader(path: str, stop, errors) -> None:
    index = OperatorIndex(pathlib.Path(path))
    while not stop.is_set():
        try:
            index.load()
        except Exception as exc:  # a partial read would fail to parse
            errors.put(repr(exc))


def test_concurrent_writers_keep_every_entry(tmp_path):
    path = tmp_path / "generated_ops.json"
    OperatorIndex(path).update(lambda data: data.__setitem__("seed", {"case": "seed"}))

    stop, errors = mp.Event(), mp.Queue()
    reader = mp.Process(target=_reader, args=(str(path), stop, errors))
    reader.start()
    try:
        procs = [mp.Process(target=_writer, args=(str(path), wid)) for wid in range(WRITERS)]
        for p in procs:
            p.start()
        for p in procs:
            p.join(timeout=60)
            assert p.exitcode == 0
    finally:
        stop.set()
        reader.join(timeout=30)

    data = json.loads(path.read_text(encoding="utf-8"))
    expected = {f"w{wide}_{i:02d}" for wide in range(WRITERS) for i in range(PER_WRITER)}
    assert set(data) == expected | {"seed"}
    assert errors.empty(), f"reader saw invalid JSON: {errors.get()}"


def test_update_sees_previous_state(tmp_path):
    index = OperatorIndex(tmp_path / "idx.json")
    index.update(lambda d: d.__setitem__("a", 1))
    index.update(lambda d: d.__setitem__("b", d["a"] + 1))
    assert index.load() == {"a": 1, "b": 2}


def test_no_temp_files_left_behind(tmp_path):
    index = OperatorIndex(tmp_path / "idx.json")
    index.update(lambda d: d.__setitem__("a", 1))
    leftovers = [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []

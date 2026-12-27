"""実験のプロセスが読み込んだ共有ライブラリの、分け方の確かめ。実物のパッケージ、Rust、OS のパッケージの道具は、使わない。"""

import os
import platform
import sys
import sysconfig
from dataclasses import replace

from airas.verification.observation_and_record import languages
from airas.verification.observation_and_record.targets import environment, libraries


def _package(folder, name, version, files, direct_url=None):
    """folder に、パッケージ name を入れた形（配布物の記録と、ファイル）を作る。"""
    information = folder / f"{name}-{version}.dist-info"
    information.mkdir(parents=True)
    (information / "METADATA").write_text(f"Name: {name}\nVersion: {version}\n")
    for file in files:
        (folder / file).parent.mkdir(parents=True, exist_ok=True)
        (folder / file).write_text("")
    (information / "RECORD").write_text("".join(f"{file},,\n" for file in files))
    if direct_url:
        (information / "direct_url.json").write_text(direct_url)


def test_the_packages_of_a_folder_are_read_with_their_files(tmp_path):
    folder = tmp_path / "site-packages"
    _package(folder, "RoadRunner", "2.7.0", ["roadrunner/libs/libroadrunner.so.2"])
    git = '{"url": "https://example.com/sbml.git", "vcs_info": {"commit_id": "abc"}}'
    _package(folder, "sbml", "5.20", ["sbml/_libsbml.so"], git)
    packages, from_git, files = libraries.python_packages([str(folder)])
    assert packages == [["roadrunner", "2.7.0"], ["sbml", "5.20"]]
    assert from_git == [["sbml", "https://example.com/sbml.git", "abc"]]
    assert files == {
        str(folder / "roadrunner/libs/libroadrunner.so.2"),
        str(folder / "sbml/_libsbml.so"),
    }
    assert libraries.python_packages([]) == ([], [], set())


def test_an_embedded_python_is_found_from_its_library(tmp_path):
    library = tmp_path / "python/lib/x86_64-linux-gnu/libpython3.12.so.1.0"
    versions, interpreters, folders = libraries.used_pythons(
        [str(library), "/usr/lib/libc.so.6", "/opt/libpython3.12.so"], ["/usr/bin/bash"]
    )
    # 実行できる処理系が無ければ、ライブラリの名前の版まで
    assert versions == ["Python 3.12"]
    assert interpreters == []
    standard = str(tmp_path / "python/lib/python3.12")
    assert str(library) in folders and standard in folders
    assert libraries.in_folder(f"{standard}/lib-dynload/_ssl.so", folders)
    assert libraries.in_folder(str(library), folders)
    # 標準ライブラリの置き場の下でも、パッケージの置き場のものは、処理系のものではない
    assert not libraries.in_folder(f"{standard}/site-packages/x/y.so", folders)
    assert not libraries.in_folder("/opt/libpython3.12.so", folders)


def test_a_python_that_was_started_is_found_from_its_program():
    program = os.path.realpath(sys.executable)
    versions, interpreters, folders = libraries.used_pythons([], [program])
    assert versions == [f"CPython {platform.python_version()}"]
    assert [os.path.realpath(i) for i in interpreters] == [program]
    assert os.path.realpath(sysconfig.get_path("stdlib")) in folders


def test_a_library_of_a_locked_crate_belongs_to_the_dependencies(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "Cargo.lock").write_text(
        '[[package]]\nname = "experiment"\nversion = "0.1.0"\n'
        '[[package]]\nname = "libz-sys"\nversion = "1.1.20"\nsource = "registry+x"\n'
    )
    target = str(tmp_path / "target")
    monkeypatch.setattr(languages, "_rust_folders", lambda: ("/rust", target))
    owns = languages.LANGUAGES["rust"].owns_library
    hash16 = "0123456789abcdef"
    assert owns([], "/rust/lib/libstd-1.so")
    assert owns([], f"{target}/release/build/libz-sys-{hash16}/out/lib/libz.so.1")
    assert owns([], f"{target}/release/deps/liblibz_sys-{hash16}.so")
    assert owns([], "/home/u/.cargo/registry/src/index/libz-sys-1.1.20/libz.so")
    # 自作のクレートのビルドが作ったものと、Cargo.lock に無いクレートのものは、依存ライブラリではない
    assert not owns([], f"{target}/release/build/experiment-{hash16}/out/libown.so")
    assert not owns([], "/home/u/.cargo/registry/src/index/other-1.0.0/libother.so")
    assert not owns([], "/opt/lib/libz.so.1")


def test_the_code_record_adds_the_embedded_python_and_lists_unknown_libraries(
    tmp_path, monkeypatch
):
    folder = tmp_path / "venv/lib/python3.12/site-packages"
    _package(folder, "roadrunner", "2.7.0", ["roadrunner/libroadrunner.so"])
    python = str(tmp_path / "python/lib/libpython3.12.so.1.0")
    opened = [
        python,
        os.path.realpath(folder / "roadrunner/libroadrunner.so"),
        os.path.realpath(folder / "copied/libown.so"),
        "/usr/lib/libc.so.6",
        "/crate/libz.so",
        "/opt/driver/libcuda.so.1",
    ]
    monkeypatch.setattr(
        environment, "in_os_package", lambda path: path.startswith("/usr/")
    )

    def language(lists_python):
        return languages.Language(
            build_environment={},
            libraries=lambda command: ("rustc 1.101.0", [["serde", "1.0"]], []),
            find_library_names=None,
            lists_python=lists_python,
            owns_library=lambda command, library: library.startswith("/crate/"),
        )

    config = {"languages": ["rust"], "command": ["run"], "setup_command": ["build"]}
    observed = {
        "libraries": opened,
        "packageFolders": [str(folder)],
        "programs": ["/x/target/release/run"],
    }
    monkeypatch.setitem(environment.LANGUAGES, "rust", language(False))
    record = environment.code_record(config, {"A": "1"}, observed)
    assert record["languages"] == ["rustc 1.101.0"]
    assert record["dependencies"] == [
        ["python", "Python 3.12"],
        ["python:roadrunner", "2.7.0"],
        ["serde", "1.0"],
    ]
    # パッケージの記録に無いファイルと、どこのものでもないファイルが、不明なライブラリ
    assert record["unknownLibraries"] == [opened[2], "/opt/driver/libcuda.so.1"]
    assert record["environmentVariables"] == [["A", "1"]]
    # 依存ライブラリに Python のパッケージが入っている言語では、足さない
    monkeypatch.setitem(environment.LANGUAGES, "rust", language(True))
    record = environment.code_record(config, {}, observed)
    assert record["dependencies"] == [["serde", "1.0"]]


def test_the_second_language_is_read_from_the_observation(tmp_path, monkeypatch):
    folder = tmp_path / "venv/lib/python3.12/site-packages"
    _package(folder, "numpy", "2.5.5", ["numpy/__init__.py"])
    # どちらの言語にも、同じ名前の依存ライブラリがある
    (tmp_path / "Cargo.lock").write_text(
        '[[package]]\nname = "numpy"\nversion = "0.25.0"\nsource = "registry+x"\n'
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        languages, "_output", lambda *arguments, **options: "rustc 1.101.0 (abc)"
    )
    program = os.path.realpath(sys.executable)
    observed = {"libraries": [], "packageFolders": [str(folder)], "programs": [program]}
    config = {
        "languages": ["rust", "python"],
        "command": ["target/release/run"],
        "setup_command": ["build"],
    }
    record = environment.code_record(config, {}, observed)
    python = f"CPython {platform.python_version()}"
    assert record["languages"] == ["rustc 1.101.0", python]
    assert record["dependencies"] == [["numpy", "0.25.0"], ["python:numpy", "2.5.5"]]


def test_another_python_started_by_a_python_experiment_is_unknown(monkeypatch):
    program = os.path.realpath(sys.executable)
    standard = os.path.realpath(sysconfig.get_path("stdlib"))
    observed = {
        "libraries": [f"{standard}/lib-dynload/_ssl.so"],
        "packageFolders": [],
        "programs": ["/venv/bin/python3.12", program],
    }
    python = replace(
        languages.LANGUAGES["python"],
        libraries=lambda command: ("CPython 3.12.3", [], []),
        owns_library=lambda command, library: library.startswith("/venv/"),
    )
    monkeypatch.setitem(environment.LANGUAGES, "python", python)
    monkeypatch.setattr(environment, "in_os_package", lambda path: False)
    config = {"languages": ["python"], "command": ["p"], "setup_command": ["s"]}
    record = environment.code_record(config, {}, observed)
    assert record["languages"] == ["CPython 3.12.3"]
    assert record["unknownLibraries"] == observed["libraries"]


def test_the_library_names_are_looked_up_in_the_python_that_was_used(
    tmp_path, monkeypatch
):
    asked = []

    def find(python, folders, names):
        asked.append((python, folders))
        return [{"name": name, "found": name == "json.loads"} for name in names]

    monkeypatch.setitem(
        environment.LANGUAGES,
        "python",
        replace(languages.LANGUAGES["python"], find_library_names=find),
    )
    program = os.path.realpath(sys.executable)
    observed = {"libraries": [], "packageFolders": ["/p"], "programs": [program]}
    names = ["json.loads", "json.nothing"]

    def looked_up(*used, programs=observed["programs"]):
        config = {"languages": list(used), "command": [".venv/bin/python", "run.py"]}
        found = environment.library_names(
            config, observed | {"programs": programs}, names
        )
        return found and [entry["found"] for entry in found]

    assert looked_up("rust") is None and asked == []
    assert looked_up("python", "rust") == [True, False]
    assert asked.pop() == (".venv/bin/python", [])
    assert looked_up("rust", "python") == [True, False]
    assert os.path.realpath(asked[0][0]) == program and asked[0][1] == ["/p"]
    assert looked_up("rust", "python", programs=[]) == [False, False]

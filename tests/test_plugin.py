import pytest


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("PROMPT_SNAPSHOT_UPDATE", raising=False)


PROMPT_TEST = """
def build(question):
    return [{"role": "user", "content": f"Answer with citations.\\n\\n{question}"}]

def test_prompt(prompt_snapshot):
    prompt_snapshot(build("What is RAG?"))
"""


def test_first_run_creates_snapshot_next_to_the_test(pytester):
    pytester.makepyfile(test_rag=PROMPT_TEST)
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)
    result.stdout.fnmatch_lines(["prompt snapshots: 1 created"])
    snap = pytester.path / "__prompt_snapshots__" / "test_rag" / "test_prompt.txt"
    assert snap.read_text() == (
        "--- messages[0] user ---\nAnswer with citations.\n\nWhat is RAG?\n"
    )
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)
    result.stdout.fnmatch_lines(["prompt snapshots: 1 matched"])


def test_changed_prompt_fails_with_diff_then_update_accepts_it(pytester):
    pytester.makepyfile(test_rag=PROMPT_TEST)
    pytester.runpytest().assert_outcomes(passed=1)
    pytester.makepyfile(test_rag=PROMPT_TEST.replace("with citations", "briefly"))

    result = pytester.runpytest()
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "*prompt snapshot 'test_prompt' changed*",
            "*-Answer with citations.",
            "*+Answer briefly.",
            "*--prompt-snapshot-update*",
        ]
    )

    result = pytester.runpytest("--prompt-snapshot-update")
    result.assert_outcomes(passed=1)
    result.stdout.fnmatch_lines(["prompt snapshots: 1 updated"])
    pytester.runpytest().assert_outcomes(passed=1)


def test_env_var_also_updates(pytester, monkeypatch):
    pytester.makepyfile(test_rag=PROMPT_TEST)
    pytester.runpytest()
    pytester.makepyfile(test_rag=PROMPT_TEST.replace("with citations", "briefly"))
    monkeypatch.setenv("PROMPT_SNAPSHOT_UPDATE", "1")
    pytester.runpytest().assert_outcomes(passed=1)


def test_missing_snapshot_fails_on_ci(pytester, monkeypatch):
    monkeypatch.setenv("CI", "true")
    pytester.makepyfile(test_rag=PROMPT_TEST)
    result = pytester.runpytest()
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*'test_prompt' does not exist*"])
    assert not (pytester.path / "__prompt_snapshots__").exists()


def test_names_for_params_classes_and_repeated_calls(pytester):
    pytester.makepyfile(
        test_names="""
        import pytest

        @pytest.mark.parametrize("lang", ["en", "pt br"])
        def test_param(prompt_snapshot, lang):
            prompt_snapshot(f"Reply in {lang}.")

        class TestA:
            def test_same(self, prompt_snapshot):
                prompt_snapshot("a")

        class TestB:
            def test_same(self, prompt_snapshot):
                prompt_snapshot("b")
                prompt_snapshot("b2")
                prompt_snapshot("explicit", "custom-name")
        """
    )
    pytester.runpytest().assert_outcomes(passed=4)
    names = sorted(
        p.name for p in (pytester.path / "__prompt_snapshots__" / "test_names").iterdir()
    )
    assert names[:4] == [
        "TestA.test_same.txt",
        "TestB.test_same-2.txt",
        "TestB.test_same.txt",
        "custom-name.txt",
    ]
    assert names[4] == "test_param_en-" + names[4].split("-")[1]
    assert names[5].startswith("test_param_pt_br-")
    assert len(names) == 6


def test_same_explicit_name_in_two_tests_is_an_error(pytester):
    pytester.makepyfile(
        test_clash="""
        def test_one(prompt_snapshot):
            prompt_snapshot("one", "shared")

        def test_two(prompt_snapshot):
            prompt_snapshot("two", "shared")
        """
    )
    result = pytester.runpytest()
    result.assert_outcomes(passed=1, failed=1)
    result.stdout.fnmatch_lines(["*'shared' is already used by test_clash.py::test_one*"])


def test_scrubbers_and_return_value(pytester):
    pytester.makepyfile(
        test_scrub="""
        import datetime
        from prompt_snapshot import ISO_DATE, Outcome

        def test_today(prompt_snapshot):
            today = datetime.date.today().isoformat()
            outcome = prompt_snapshot(f"Today is {today}.", scrubbers=[ISO_DATE])
            assert outcome in (Outcome.CREATED, Outcome.MATCHED)
            assert prompt_snapshot.directory.name == "test_scrub"
        """
    )
    pytester.runpytest().assert_outcomes(passed=1)
    snap = pytester.path / "__prompt_snapshots__" / "test_scrub" / "test_today.txt"
    assert snap.read_text() == "Today is <date>."


def test_no_summary_line_without_snapshots(pytester):
    pytester.makepyfile(test_plain="def test_x():\n    assert True\n")
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)
    result.stdout.no_fnmatch_line("prompt snapshots:*")


def test_option_is_listed_in_help(pytester):
    pytester.runpytest("--help").stdout.fnmatch_lines(["*--prompt-snapshot-update*"])


def test_repeated_unnamed_calls_with_a_long_test_id(pytester):
    long_param = "p" * 110
    pytester.makepyfile(
        test_long=f"""
        import pytest

        @pytest.mark.parametrize("x", ["{long_param}"])
        def test_x(prompt_snapshot, x):
            prompt_snapshot("one")
            prompt_snapshot("two")
        """
    )
    pytester.runpytest().assert_outcomes(passed=1)
    files = list((pytester.path / "__prompt_snapshots__" / "test_long").iterdir())
    assert len(files) == 2
    assert all(len(f.stem) <= 120 for f in files)

from eval.run_eval import run


def test_fixed_cases():
    cases = list(run())
    assert len(cases) == 10
    assert not [r for r in cases if not r["passed"]]

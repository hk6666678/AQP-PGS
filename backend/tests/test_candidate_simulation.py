"""Acceptance of the local synthetic training and holdout workflow."""
from aqp.candidate_simulation import run_simulation


def test_simulation_trains_and_evaluates_both_models() -> None:
    _, splits, results = run_simulation()
    assert set(splits) == {"train", "validation", "test"}
    students = [{sample.student_id for sample in split} for split in splits.values()]
    assert sum(map(len, students)) == len(set.union(*students))
    for split, group in zip(splits.values(), students, strict=True):
        assert len(group) >= 2
        assert len(split) == 2 * len(group)
        for student in group:
            assert {sample.stage for sample in split if sample.student_id == student} == {"培养中期", "论文评阅期"}
        assert {sample.label for sample in split} == {0, 1}
    assert set(results) == {"decision_tree", "neural_network"}
    for result in results.values():
        assert set(result) == {"validation", "test"}
        for name, correct in result.items():
            assert correct == len(splits[name])

import pytest
from test_design import params
from tools.design import build
from tools.notes import check_note


@pytest.mark.parametrize("text", ["熔断器 63 A","熔断器 15.2 A","已经通过实机验证","采用 LC1D99"])
def test_reject_note(text):
    with pytest.raises(ValueError):
        check_note(text, build(params()))


def test_note_reference():
    check_note("第1步，图2-1，电机线电流 15.2 A，功率 7.5 kW。", build(params()))

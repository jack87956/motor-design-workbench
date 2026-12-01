import itertools
import pytest
from test_design import params
from tools.design import build
from tools.fx2n import instructions


def execute(lines, memory):
    acc = False
    for line in lines:
        if line == "END":
            break
        op, address = line.split()
        value = memory.get(address,False)
        if op == "LD": acc = value
        elif op == "AND": acc &= value
        elif op == "ANI": acc &= not value
        elif op == "OR": acc |= value
        elif op == "OUT": memory[address] = acc
        else: raise AssertionError(op)


@pytest.mark.parametrize("mode", ["direct","reverse"])
def test_instructions_against_reference(mode):
    from tools.ir import reference
    ir = build(params(mode))["ir"]
    lines = instructions(ir)
    addresses = {r["器件"]:r["地址"] for r in ir["io"]}
    inputs = [r["器件"] for r in ir["io"] if r["方向"]=="输入"]
    samples = [frozenset(k for k,v in zip(inputs,bits) if v)|{"POWER"}
               for bits in itertools.product([0,1],repeat=len(inputs))]
    from collections import deque
    todo = deque([(frozenset(),frozenset())])
    seen = set(todo)
    while todo:
        state, before = todo.popleft()
        for now in samples:
            mem = {addresses[k]:k in now for k in inputs}
            mem.update({addresses[k]:k in state for k in ir["outputs"]})
            mem.update(M8000=True,M8002=not before,M0={"FR","SB0","POWER"} <= before)
            for i,t in enumerate(ir["transitions"]): mem[f"M{10+i}"] = t["rising"] in before
            execute(lines,mem)
            actual = frozenset(k for k in ir["outputs"] if mem[addresses[k]])
            assert actual == reference(mode,state,before,now)
            if (actual,now) not in seen:
                seen.add((actual,now))
                todo.append((actual,now))

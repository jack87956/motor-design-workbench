from tools.site import candidate_rows


def test_conditioned_candidate():
    text = "器件,候选规格,资料出处,敷设方式,环境温度,线路长度,成组校正,保护配合,短路耐受,压降\nW,夹具导线,夹具计算书1,条件1,条件2,条件3,条件4,条件5,条件6,条件7"
    result = candidate_rows(text,"materials/计算.csv")
    assert result[0]["status"] == "pending" and result[0]["candidate"] == "夹具导线"
    row = candidate_rows(text.replace("条件3",""),"materials/计算.csv")[0]
    assert not row["candidate"] and "线路长度" in row["missing"]

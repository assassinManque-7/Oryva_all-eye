"""Hand-worked PAB cases. Expected numbers were computed on paper, not by the code."""
import numpy as np

from src.plan import find_runs, roll_pab

H = 8


def z():
    return np.zeros(H)


def test_planned_orders_beyond_fence_keep_balance_positive():
    # on-hand 100, demand 40/wk with a spike of 100 in week 5, PO of 120 lands week 3,
    # lead time 2 -> fence = week 3, MOQ 100, capacity 150/wk
    demand = np.array([40, 40, 40, 40, 100, 40, 40, 40], float)
    firm = z(); firm[2] = 120
    res = roll_pab(100, firm, z(), demand, z(), fence_week=3, moq=100, case=1, cap_remaining=np.full(H, 150.0))
    #   w1 100-40=60 | w2 20 | w3 20+120-40=100 | w4 60 | w5 60-100=-40 -> order 100 -> 60
    #   w6 20 | w7 -20 -> order 100 -> 80 | w8 40
    assert list(res["closing"]) == [60, 20, 100, 60, 60, 20, 80, 40]
    assert list(res["planned"]) == [0, 0, 0, 0, 100, 0, 100, 0]
    assert list(res["opening"]) == [100, 60, 20, 100, 60, 60, 20, 80]
    assert find_runs(res["closing"]) == []


def test_shortage_inside_fence_cannot_be_fixed_by_ordering():
    # on-hand 30, demand 40/wk, lead time 2 -> weeks 1-2 are firm, no new supply possible
    demand = np.full(H, 40.0)
    res = roll_pab(30, z(), z(), demand, z(), fence_week=3, moq=100, case=1, cap_remaining=np.full(H, 500.0))
    #   w1 -10 | w2 -50 | w3 -90 -> order max(90,100)=100 -> 10 | w4 -30 -> order 100 -> 70 ...
    assert list(res["closing"][:4]) == [-10, -50, 10, 70]
    assert find_runs(res["closing"]) == [(1, 2)]
    assert res["orders"][0] == {"arrival": 3, "need_week": 3, "required": 90.0, "qty": 100.0, "capped": False}


def test_capacity_below_moq_means_no_order_and_shortage_persists():
    demand = np.full(H, 40.0)
    cap = np.full(H, 60.0)                      # can never ship a 100-unit MOQ
    res = roll_pab(30, z(), z(), demand, z(), fence_week=3, moq=100, case=1, cap_remaining=cap)
    assert list(res["closing"]) == [-10, -50, -90, -130, -170, -210, -250, -290]
    assert all(o["capped"] and o["qty"] == 0 for o in res["orders"])
    assert find_runs(res["closing"]) == [(1, 8)]


def test_pull_ahead_uses_earlier_spare_capacity():
    # need arises week 5 but week 5 has no capacity; week 4 does -> order lands week 4
    demand = np.array([0, 0, 0, 0, 50, 0, 0, 0], float)
    cap = np.array([0, 0, 0, 200, 0, 0, 0, 0], float)
    res = roll_pab(0, z(), z(), demand, z(), fence_week=3, moq=100, case=1, cap_remaining=cap)
    assert list(res["planned"]) == [0, 0, 0, 100, 0, 0, 0, 0]
    assert list(res["closing"]) == [0, 0, 0, 100, 50, 50, 50, 50]
    assert list(res["opening"]) == [0, 0, 0, 0, 100, 50, 50, 50]
    assert cap[3] == 100


def test_case_rounding_and_dependent_demand():
    # case size 12: a 30-unit gap with MOQ 20 rounds up to 36
    dep = z(); dep[3] = 30
    res = roll_pab(0, z(), z(), z(), dep, fence_week=1, moq=20, case=12)
    assert res["planned"][3] == 36
    assert res["closing"][3] == 6


def test_production_counts_as_supply():
    prod = np.full(H, 40.0)
    res = roll_pab(10, z(), prod, np.full(H, 40.0), z(), fence_week=H + 1)
    assert list(res["closing"]) == [10] * H


def test_find_runs():
    assert find_runs(np.array([1, -1, -2, 0, -3, 5, -1])) == [(2, 3), (5, 5), (7, 7)]

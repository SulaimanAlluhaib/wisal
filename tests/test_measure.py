import pytest

from backend import measure


def test_wilson_matches_the_published_example():
    lo, hi = measure.wilson(81, 263)  # Newcombe 1998, Table I
    assert (round(lo, 4), round(hi, 4)) == (0.2553, 0.3662)
    assert measure.wilson(0, 10)[0] == 0.0 and round(measure.wilson(10, 10)[1], 9) == 1.0


@pytest.mark.parametrize("k1,n1,k2,n2,low,high", [
    (56, 70, 48, 80, 0.0524, 0.3339),  # Newcombe 1998, Table II, method 10
    (9, 10, 3, 10, 0.1705, 0.8090),
])
def test_newcombe_matches_the_published_examples(k1, n1, k2, n2, low, high):
    d, lo, hi = measure.newcombe(k1, n1, k2, n2)
    assert (round(lo, 4), round(hi, 4)) == (low, high) and lo < d < hi


def test_cohort_counts_every_assigned_line_and_keeps_the_planted_effect_modest():
    cohort = measure.build_cohort(measure.COHORT_SEED)
    s = measure.summary(cohort)
    c, h = s["arms"]["contacted"], s["arms"]["holdout"]
    assert c["n"] + h["n"] == len(cohort) == measure.COHORT_N  # answered or not, every line counts
    assert c["answered"] < c["n"] and h["answered"] == 0
    assert 500 <= c["n"] <= 650 and 100 <= h["n"] <= 140
    assert abs(c["rate"] - 0.57) < 0.02 and abs(h["rate"] - 0.52) < 0.02
    assert s["low_pp"] < s["diff_pp"] < s["high_pp"] and s["break_even_pp"] == measure.BREAK_EVEN_PP == 3.2
    assert s["synthetic"] and s["verdict"] in ("not_yet_clear", "positive_not_yet_break_even", "above_break_even")


def test_verdicts():
    big = [{"arm": "contacted", "answered": True, "paid": i < 700} for i in range(1000)] + \
          [{"arm": "holdout", "answered": False, "paid": i < 500} for i in range(1000)]
    assert measure.summary(big)["verdict"] == "above_break_even"

from tremor import region_eval as rev


def test_allocation_is_proportional_and_sums_to_n():
    counts = {"2019": 137, "2025": 42, "2026": 688, "2016": 6}
    take = rev.allocate(counts, 100)
    assert sum(take.values()) == 100
    for y, c in counts.items():
        assert abs(take[y] - 100 * c / sum(counts.values())) < 1


def test_draw_is_fixed_by_the_seed_not_the_input_order():
    events = [(f"e{i}", f"{2015 + i % 12}-06-01") for i in range(500)]
    a = rev.draw(events, 100, seed=7)
    assert a == rev.draw(list(reversed(events)), 100, seed=7)
    assert a != rev.draw(events, 100, seed=8)
    assert len(set(a)) == 100


def test_score_counts_type_and_date_among_real_events_only():
    rows = ([{"real": "y", "type_ok": "y", "date_ok": "y"}] * 8
            + [{"real": "y", "type_ok": "n", "date_ok": "y"}]
            + [{"real": "n"}])
    s = rev.score(rows)
    assert (s["real"]["k"], s["real"]["n"]) == (9, 10)
    assert (s["type_ok"]["k"], s["type_ok"]["n"]) == (8, 9)
    assert (s["all_ok"]["k"], s["all_ok"]["n"]) == (8, 10)


def test_wilson_matches_known_values_and_stays_in_bounds():
    lo, hi = rev.wilson(90, 100)
    assert round(lo, 3) == 0.826 and round(hi, 3) == 0.945
    lo, hi = rev.wilson(100, 100)
    assert hi > 0.9999 and 0.96 < lo < 0.97  # 100/100 still leaves room below 100%

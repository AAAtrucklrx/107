from tools.recommendation_catalog import rank_discovery_candidates


def page(cid, name, hw, count=30, rating=9.7):
    return dict(id=cid, name=name, hw_avg=hw, hw_count=count,
                diff_avg=8, diff_count=count, score_avg=8, score_count=count,
                rating_avg=rating, rating_count=count)


def test_rank_pages_before_collapsing_and_ignore_automatic_interests():
    rows = [page(1, '艺术赏析', 2, 1, 10), page(2, '艺术赏析', 9.9),
            page(3, '计算机', 5)]
    request = {'preferences': {'workload': 'low'}}
    ranked = rank_discovery_candidates(rows, request, {'interests': ['计算机'], '_auto_interests': True})
    assert ranked[0]['id'] == 2
    assert ranked[0]['selected_page_id'] == 2
    assert ranked[0]['alternative_pages'][0]['id'] == 1


def test_reliable_candidate_survives_400_perfect_pages():
    rows = [page(i, f'满分{i}', 8, 1, 10) for i in range(1, 402)]
    rows.append(page(500, '交响乐赏析', 9.92, 88))
    assert rank_discovery_candidates(rows, {'preferences': {'workload': 'low'}}, {})[0]['id'] == 500


def test_unknown_hard_attendance_is_excluded_but_soft_retained():
    rows = [page(1, '艺术赏析', 9)]
    request = {'preferences': {'attendance': 'no_attendance'}, 'hard_fields': ['attendance']}
    assert rank_discovery_candidates(rows, request, {}) == []
    request['hard_fields'] = []
    assert rank_discovery_candidates(rows, request, {})[0]['_rank']['uncertainty_notes']


def test_only_teacher_preference_is_hard_not_workload():
    row = page(1, '艺术赏析', 3)
    row['teacher_names'] = ['王老师']
    result = rank_discovery_candidates([row], {'preferences': {'workload': 'low', 'teachers': ['王老师']}, 'hard_fields': ['teachers']}, {})
    assert len(result) == 1


def test_hard_teacher_does_not_match_name_prefix():
    row = page(1, '艺术', 9); row['teacher_names'] = ['龚伟峰']
    assert not rank_discovery_candidates([row], {'preferences': {'teachers':['龚伟']}, 'hard_fields':['teachers']}, {})


def test_high_difficulty_wants_challenge_and_any_is_neutral():
    easy, difficult = page(1,'简单',8), page(2,'困难',8)
    easy['diff_avg'], difficult['diff_avg'] = 10, 3
    assert rank_discovery_candidates([easy,difficult], {'preferences':{'difficulty':'high'}}, {})[0]['id'] == 2
    assert len(rank_discovery_candidates([easy,difficult], {'preferences':{'workload':'any'}, 'hard_fields':['workload']}, {})) == 2


def test_soft_attendance_evidence_changes_ranking():
    unknown, known = page(1,'未知',8), page(2,'已知',8)
    known['evidence_summary'] = {'attendance': {'status':'known','value':'no_attendance'}}
    assert rank_discovery_candidates([unknown,known], {'preferences':{'attendance':'no_attendance'}}, {})[0]['id'] == 2

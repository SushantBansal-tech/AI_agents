from app.scoring import label_for_score, score_lead


def test_hot_lead_full_signals():
    qualification = {"budget_band": "2l_plus", "decision_maker": True, "urgency": "this_month"}
    score = score_lead(qualification, source="ads_referral", replied_within_hour=True)
    assert score >= 70
    assert label_for_score(score) == "hot"


def test_cold_lead_no_signals():
    score = score_lead({}, source="website")
    assert score == 0
    assert label_for_score(score) == "cold"


def test_warm_lead_partial_signals():
    qualification = {"budget_band": "50k_2l", "urgency": "this_quarter"}
    score = score_lead(qualification, source="website")
    assert 40 <= score < 70
    assert label_for_score(score) == "warm"


def test_no_response_penalty_pulls_score_down():
    qualification = {"budget_band": "2l_plus", "decision_maker": True, "urgency": "this_month"}
    high_score = score_lead(qualification, source="ads_referral")
    penalized_score = score_lead(qualification, source="ads_referral", consecutive_no_response=3)
    assert penalized_score < high_score
    assert penalized_score >= 0  # never goes negative

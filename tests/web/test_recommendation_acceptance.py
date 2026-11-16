"""Actual parser + actual recommendation tool, public SQLite only."""
from scripts.public_recommendation_regression import run_acceptance


def test_offline_public_recommendation_acceptance():
    result=run_acceptance()
    assert result['passed']
    assert len(result['cases']) == 15
    assert result['rated_pages'] == 5509
    assert result['network_calls'] == 0

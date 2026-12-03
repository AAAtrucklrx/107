"""Actual parser + actual recommendation tool, public SQLite only."""
from contextlib import closing
import sqlite3

from scripts.public_recommendation_regression import ROOT, run_acceptance


def test_offline_public_recommendation_acceptance():
    result=run_acceptance()
    assert result['passed']
    assert len(result['cases']) == 15
    # Derive the expected pool from raw reviews in the snapshot being tested.
    snapshot = ROOT / 'data/course_data.db'
    with closing(sqlite3.connect(snapshot.as_uri() + '?mode=ro', uri=True)) as db:
        rated_pages = db.execute(
            'SELECT COUNT(DISTINCT course_id) FROM reviews WHERE stars > 0'
        ).fetchone()[0]
    assert result['rated_pages'] == rated_pages
    assert result['network_calls'] == 0

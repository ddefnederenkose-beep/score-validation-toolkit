"""From earnings-engine tests/test_exposure.py (@ 670cf61): only the ols_hac test."""

import numpy as np

from score_validation.stats.hac import ols_hac


def test_hac_matches_ols_beta():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(300, 2))
    y = 1 + X @ np.array([2.0, -1.0]) + rng.normal(0, 0.1, 300)
    b, se = ols_hac(y, X)
    assert np.allclose(b, [2.0, -1.0], atol=0.05) and (se > 0).all()

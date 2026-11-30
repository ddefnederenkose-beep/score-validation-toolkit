"""OLS with Newey-West (HAC) standard errors.

Use it when regression residuals are autocorrelated, e.g. overlapping-window returns or daily
returns of assets that close at different times.
"""

from __future__ import annotations

import numpy as np


def ols_hac(y: np.ndarray, X: np.ndarray, lags: int = 5) -> tuple[np.ndarray, np.ndarray]:
    X1 = np.column_stack([np.ones(len(y)), X])
    XtXi = np.linalg.inv(X1.T @ X1)
    beta = XtXi @ X1.T @ y
    u = y - X1 @ beta
    S = (X1 * u[:, None]).T @ (X1 * u[:, None])
    for k in range(1, lags + 1):
        G = (X1[k:] * u[k:, None]).T @ (X1[:-k] * u[:-k, None])
        S += (1 - k / (lags + 1)) * (G + G.T)
    cov = XtXi @ S @ XtXi
    return beta[1:], np.sqrt(np.diag(cov))[1:]

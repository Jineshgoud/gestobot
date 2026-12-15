"""
hand_tracking/kalman_filter.py
==============================
2-D Kalman filter for smoothing raw MediaPipe landmark coordinates.

Why we need this
----------------
Raw MediaPipe (x, y) values are jittery due to hand micro-tremors and
per-frame noise.  A Kalman filter maintains an internal model of position
AND velocity, predicts where the hand *should* be next frame, then blends
that prediction with the noisy measurement.  Result: visibly smooth arm
movement with minimal lag.

Design: constant-velocity model, 4-state vector [x, y, vx, vy].
"""

from __future__ import annotations

import numpy as np

# Safe config import: works both standalone and when 'main' is uvicorn's server module
try:
    from main.config import KALMAN_PROCESS_NOISE, KALMAN_MEASUREMENT_NOISE
except (ImportError, ModuleNotFoundError):
    # Fallback: load config directly from file path
    import importlib.util, pathlib
    _cfg_path = pathlib.Path(__file__).parent.parent / "main" / "config.py"
    _spec = importlib.util.spec_from_file_location("gestobot_config", _cfg_path)
    _cfg = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_cfg)
    KALMAN_PROCESS_NOISE = _cfg.KALMAN_PROCESS_NOISE
    KALMAN_MEASUREMENT_NOISE = _cfg.KALMAN_MEASUREMENT_NOISE


class KalmanFilter2D:
    """
    Constant-velocity 2-D Kalman filter.

    Parameters
    ----------
    process_noise : float
        How much we trust the motion model.
        Lower  → smoother output, higher lag.
        Higher → more responsive, less smoothing.
    measurement_noise : float
        How noisy we assume the measurements are.
        Higher → heavier smoothing, more lag.
    """

    def __init__(
        self,
        process_noise: float = KALMAN_PROCESS_NOISE,
        measurement_noise: float = KALMAN_MEASUREMENT_NOISE,
    ) -> None:
        # State vector: [x, y, vx, vy]
        self.state: np.ndarray = np.zeros(4, dtype=float)

        # State transition matrix  (position += velocity each step)
        self.F: np.ndarray = np.array(
            [[1, 0, 1, 0],
             [0, 1, 0, 1],
             [0, 0, 1, 0],
             [0, 0, 0, 1]],
            dtype=float,
        )

        # Measurement matrix  (we only observe x, y — not velocity)
        self.H: np.ndarray = np.array(
            [[1, 0, 0, 0],
             [0, 1, 0, 0]],
            dtype=float,
        )

        # Error covariance matrix  (start with high uncertainty)
        self.P: np.ndarray = np.eye(4, dtype=float) * 1_000.0

        # Process noise covariance
        self.Q: np.ndarray = np.eye(4, dtype=float) * process_noise

        # Measurement noise covariance
        self.R: np.ndarray = np.eye(2, dtype=float) * measurement_noise

        self._initialized: bool = False

    # ── Public API ────────────────────────────────────────────────────────────

    def update(self, x: float, y: float) -> tuple[int, int]:
        """
        Feed one noisy measurement; return the smoothed estimate.

        Parameters
        ----------
        x, y : float
            Raw pixel coordinates from MediaPipe.

        Returns
        -------
        (smoothed_x, smoothed_y) : tuple[int, int]
            Filtered pixel coordinates (integer, ready for drawing).
        """
        measurement = np.array([x, y], dtype=float)

        # On the very first call just seed the state — no previous model.
        if not self._initialized:
            self.state[:2] = measurement
            self._initialized = True
            return int(x), int(y)

        # ── PREDICT ──────────────────────────────────────────────────────────
        predicted_state = self.F @ self.state
        predicted_P     = self.F @ self.P @ self.F.T + self.Q

        # ── UPDATE ───────────────────────────────────────────────────────────
        innovation = measurement - self.H @ predicted_state
        S          = self.H @ predicted_P @ self.H.T + self.R
        K          = predicted_P @ self.H.T @ np.linalg.inv(S)   # Kalman gain

        self.state = predicted_state + K @ innovation
        self.P     = (np.eye(4) - K @ self.H) @ predicted_P

        return int(self.state[0]), int(self.state[1])

    def reset(self) -> None:
        """
        Reset the filter to its uninitialised state.

        Call this whenever a hand is lost and then re-detected, so stale
        velocity estimates from the previous tracking session don't corrupt
        the new one.
        """
        self.state         = np.zeros(4, dtype=float)
        self.P             = np.eye(4, dtype=float) * 1_000.0
        self._initialized  = False

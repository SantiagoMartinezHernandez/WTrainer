"""Camera UVC auto-exposure helper and fast adaptive software luminosity normalizer."""

import math
import os
import shutil
import subprocess

import cv2
import numpy as np


_V4L2_AUTO_CONTROLS = (
    "auto_exposure=3",
    "exposure_auto=3",
    "exposure_dynamic_framerate=1",
    "white_balance_automatic=1",
    "white_balance_temperature_auto=1",
    "backlight_compensation=1",
    "focus_automatic_continuous=1",
    "focus_auto=1",
)


def configure_v4l2_auto_exposure(device: str = "/dev/video0") -> bool:
    """Best-effort enablement of native webcam auto-exposure/WB/focus via `v4l2-ctl`."""
    if not device or not os.path.exists(device):
        return False
    v4l2_ctl = shutil.which("v4l2-ctl")
    if not v4l2_ctl:
        return False

    applied_any = False
    for ctrl in _V4L2_AUTO_CONTROLS:
        try:
            res = subprocess.run(
                [v4l2_ctl, "-d", device, "--set-ctrl", ctrl],
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            if res.returncode == 0:
                applied_any = True
        except Exception:
            continue
    return applied_any


class AutoLuminosity:
    """Fast (<2 ms) adaptive gamma + CLAHE normalizer for low-light or blown-out rooms."""

    def __init__(
        self,
        target_luma: float = 128.0,
        deadband_low: float = 105.0,
        deadband_high: float = 155.0,
        ema_alpha: float = 0.18,
        min_gamma: float = 0.55,
        max_gamma: float = 1.85,
        clahe_dark_threshold: float = 92.0,
    ):
        self.target_luma = float(target_luma)
        self.deadband_low = float(deadband_low)
        self.deadband_high = float(deadband_high)
        self.ema_alpha = float(ema_alpha)
        self.min_gamma = float(min_gamma)
        self.max_gamma = float(max_gamma)
        self.clahe_dark_threshold = float(clahe_dark_threshold)

        self._ema_luma: float | None = None
        self._lut_cache: dict[float, np.ndarray] = {}
        self._clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))

    def _get_gamma_lut(self, gamma_q: float) -> np.ndarray:
        lut = self._lut_cache.get(gamma_q)
        if lut is None:
            idx = np.arange(256, dtype=np.float32) / 255.0
            lut = np.clip((idx ** gamma_q) * 255.0, 0, 255).astype(np.uint8)
            self._lut_cache[gamma_q] = lut
        return lut

    def adjust(self, bgr_frame: np.ndarray | None) -> np.ndarray | None:
        """Smoothly normalize frame brightness when scene luma drifts outside the deadband."""
        if bgr_frame is None or getattr(bgr_frame, "size", 0) == 0:
            return bgr_frame
        if bgr_frame.ndim != 3 or bgr_frame.shape[2] < 3:
            return bgr_frame

        sample = bgr_frame[::8, ::8]
        # Rec.601 luma from BGR channels
        mean_luma = float(
            np.mean(
                0.114 * sample[:, :, 0] + 0.587 * sample[:, :, 1] + 0.299 * sample[:, :, 2]
            )
        )
        if mean_luma < 4.0:
            return bgr_frame

        if self._ema_luma is None:
            self._ema_luma = mean_luma
        else:
            self._ema_luma = (self.ema_alpha * mean_luma) + ((1.0 - self.ema_alpha) * self._ema_luma)

        ema_luma = self._ema_luma
        if self.deadband_low <= ema_luma <= self.deadband_high:
            return bgr_frame

        clamped_luma = max(8.0, min(248.0, ema_luma))
        gamma = math.log(self.target_luma / 255.0) / math.log(clamped_luma / 255.0)
        gamma = max(self.min_gamma, min(self.max_gamma, gamma))
        gamma_q = round(gamma * 20.0) / 20.0

        out = cv2.LUT(bgr_frame, self._get_gamma_lut(gamma_q))
        if ema_luma < self.clahe_dark_threshold:
            ycrcb = cv2.cvtColor(out, cv2.COLOR_BGR2YCrCb)
            ycrcb[:, :, 0] = self._clahe.apply(ycrcb[:, :, 0])
            out = cv2.cvtColor(ycrcb, cv2.COLOR_YCrCb2BGR)
        return out

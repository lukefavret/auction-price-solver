"""Convert Windows linear scRGB capture frames to the app's 8-bit SDR BGR."""
import os

import numpy as np


def capture_settings(env=None):
    env = os.environ if env is None else env
    mode = env.get('AUCTION_CAPTURE_COLOR', 'auto').lower()
    if mode not in ('auto', 'sdr', 'hdr'):
        raise ValueError('AUCTION_CAPTURE_COLOR must be auto, sdr, or hdr')
    override = env.get('AUCTION_HDR_SDR_WHITE_NITS')
    white = float(override) if override is not None else None
    if white is not None and not 80 <= white <= 1000:
        raise ValueError('AUCTION_HDR_SDR_WHITE_NITS must be between 80 and 1000')
    return mode, white


def scrgb_to_bgr(rgba, white_nits):
    """Use Windows' 80-nit scRGB unit and a hue-preserving highlight shoulder."""
    if rgba.ndim != 3 or rgba.shape[2] != 4 or rgba.dtype not in (np.float16, np.float32):
        raise ValueError('HDR capture must contain linear RGBA floating-point pixels')
    rgb = rgba[..., 2::-1].astype(np.float32)
    rgb *= 80 / white_nits
    np.nan_to_num(rgb, copy=False, nan=0., posinf=65504., neginf=0.)
    np.maximum(rgb, 0., out=rgb)
    peak = rgb.max(axis=2)
    # Leave diffuse colors alone below the shoulder; retain contrast in highlights.
    excess = np.maximum(peak - .85, 0.)
    scale = (.85 + .15 * excess / (.15 + excess)) / np.maximum(peak, .85)
    rgb *= scale[..., None]
    srgb = np.where(rgb <= .0031308, 12.92 * rgb, 1.055 * rgb ** (1 / 2.4) - .055)
    return np.rint(np.clip(srgb, 0., 1.) * 255).astype(np.uint8)

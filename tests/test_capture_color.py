import unittest

import cv2
import numpy as np

from capture_color import capture_settings, scrgb_to_bgr
from vision import normalize


class CaptureColorTests(unittest.TestCase):
    def test_sc_rgb_white_is_relative_to_monitor_sdr_white(self):
        # These two displays encode the same diffuse RGB at different luminances.
        base = np.array([[[.25, .5, .125, 1.]]], dtype=np.float16)
        boosted = base.copy()
        boosted[..., :3] *= 2.5
        low = scrgb_to_bgr(base, 80)
        high = scrgb_to_bgr(boosted, 200)
        np.testing.assert_array_equal(low, high)
        # BGR byte ordering and a single sRGB encoding.
        np.testing.assert_array_equal(low[0, 0], [99, 188, 137])

    def test_highlights_retain_visible_separation_and_sdr_png_round_trips(self):
        frame = np.array([[[1., 1., 1., 1.], [1.2, 1.2, 1.2, 1.],
                           [2., 2., 2., 1.], [4., 4., 4., 1.]]], dtype=np.float16)
        converted = scrgb_to_bgr(frame, 80)
        self.assertTrue(np.all(np.diff(converted[0, :, 0].astype(int)) > 0))
        normalized = scrgb_to_bgr(normalize(np.repeat(frame, 2, axis=0).astype(np.float32), channels=4), 80)
        ok, png = cv2.imencode('.png', normalized)
        self.assertTrue(ok)
        np.testing.assert_array_equal(cv2.imdecode(png, cv2.IMREAD_COLOR), normalized)

    def test_out_of_gamut_values_and_wrong_pixel_format(self):
        frame = np.array([[[float('nan'), -1., float('inf'), 1.]]], dtype=np.float16)
        np.testing.assert_array_equal(scrgb_to_bgr(frame, 203)[0, 0], [255, 0, 0])
        with self.assertRaises(ValueError):
            scrgb_to_bgr(np.zeros((2, 2, 4), dtype=np.uint8), 203)

    def test_capture_settings_default_and_manual_overrides(self):
        self.assertEqual(capture_settings({}), ('auto', None))
        self.assertEqual(capture_settings({'AUCTION_CAPTURE_COLOR': 'HDR',
                                           'AUCTION_HDR_SDR_WHITE_NITS': '240'}), ('hdr', 240.))
        for env in ({'AUCTION_CAPTURE_COLOR': 'invalid'}, {'AUCTION_HDR_SDR_WHITE_NITS': 'nan'}):
            with self.subTest(env=env), self.assertRaises(ValueError):
                capture_settings(env)

    def test_source_selects_hdr_by_monitor_and_applies_conversion_before_publish(self):
        import ctypes
        import importlib.util
        import sys
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        module_file = Path(__file__).resolve().parents[1] / 'source.py'
        spec = importlib.util.spec_from_file_location('capture_source_fixture', module_file)
        module = importlib.util.module_from_spec(spec)
        kernel = SimpleNamespace(OpenProcess=Mock(), QueryFullProcessImageNameW=Mock(), CloseHandle=Mock())
        libraries = SimpleNamespace(user32=object(), kernel32=kernel)
        with patch.object(ctypes, 'windll', libraries, create=True), patch.dict(
            sys.modules, windows_capture=SimpleNamespace(WindowsCapture=Mock()),
        ):
            spec.loader.exec_module(module)

        pixels = np.zeros((180, 320, 4), dtype=np.float16)
        pixels[..., :3] = 1
        capture = Mock()
        capture.read.return_value = pixels
        hdr_backend = Mock(return_value=capture)
        with patch.dict(sys.modules, hdr_capture=SimpleNamespace(HdrCapture=hdr_backend)), patch.dict(
            module.__dict__, capture_settings=lambda: ('auto', None),
            monitor_color=lambda hwnd: (True, 200),
            client_frame=lambda hwnd, frame: frame,
        ):
            source = module.GameSource()
            source.attach(123)
            image, stamp = source.read()
            self.assertGreater(stamp, 0)
            self.assertEqual(image.shape, (800, 1280, 3))
            self.assertEqual(image.dtype, np.uint8)
            np.testing.assert_array_equal(image[400, 640], [170, 170, 170])
            self.assertIn('RGBA16_FLOAT', source.color_status)
            source.close()
        capture.stop.assert_called_once_with()

"""Local English recognition for multiline auction clues."""
from collections import OrderedDict
from hashlib import blake2s

import cv2
import numpy as np
from tesserocr import OEM, PSM, PyTessBaseAPI

from game_english import canonical_text


class EnglishReader:
    def __init__(self, tessdata):
        self.api = PyTessBaseAPI(path=str(tessdata), lang='eng', psm=PSM.SINGLE_BLOCK, oem=OEM.LSTM_ONLY)
        self.cache = OrderedDict()

    def read(self, image, threshold=215):
        if not image.size:
            self.last_raw=''
            return '', 0.
        pixels = image.tobytes()
        key = threshold, image.shape, blake2s(pixels, digest_size=16).digest()
        if key in self.cache:
            self.cache.move_to_end(key)
            result,self.last_raw=self.cache[key]
            return result

        # All text is printed in light ink, including the colored emphasis.
        # Invert it for the English document recognizer and suppress the card texture.
        light = image.max(axis=2)
        ink = np.uint8(light >= threshold) * 255
        cleaned = cv2.resize(255 - ink, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        cleaned = cv2.copyMakeBorder(cleaned, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
        height, width = cleaned.shape
        buffer = cleaned.tobytes()
        self.api.SetImageBytes(buffer, width, height, 1, width)
        text = self.api.GetUTF8Text()
        confidence = self.api.MeanTextConf() / 100
        # Dark borders sometimes read as a trailing pipe on wrapped log rows.
        lines = (' '.join(line.strip(' |').split()) for line in text.splitlines())
        result = canonical_text(' '.join(line for line in lines if line)), confidence
        self.last_raw=text
        self.cache[key] = result,text
        if len(self.cache) > 300:
            self.cache.popitem(last=False)
        return result

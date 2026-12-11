"""Window-scoped Windows Graphics Capture with an RGBA16_FLOAT frame pool."""
import ctypes as ct
from uuid import UUID

import numpy as np
from winrt.runtime import ApartmentType, init_apartment, uninit_apartment
from winrt.windows.graphics.capture import Direct3D11CaptureFramePool
from winrt.windows.graphics.capture.interop import create_for_window
from winrt.windows.graphics.directx import DirectXPixelFormat
from winrt.windows.graphics.directx.direct3d11.interop import (
    create_direct3d11_device_from_dxgi_device, get_dxgi_surface_from_object,
)

P = ct.c_void_p
U = ct.c_uint32
HRESULT = ct.c_long
DXGI_DEVICE = UUID('54ec77fa-1377-44e6-8c32-88fd5f44c84c').bytes_le
D3D11_TEXTURE_2D = UUID('6f15aaf2-d208-4e89-9ab4-489535d34f9c').bytes_le
RGBA16_FLOAT = DirectXPixelFormat(10)


class TextureDesc(ct.Structure):
    _fields_ = [(name, U) for name in ('width', 'height', 'mip_levels', 'array_size', 'format',
                'sample_count', 'sample_quality', 'usage', 'bind_flags', 'cpu_access', 'misc_flags')]


class MappedResource(ct.Structure):
    _fields_ = [('data', P), ('row_pitch', U), ('depth_pitch', U)]


def method(obj, slot, result, *types):
    vtable = ct.cast(obj, ct.POINTER(ct.POINTER(P)))[0]
    return ct.WINFUNCTYPE(result, P, *types)(vtable[slot])


def check(result):
    if result < 0:
        raise OSError(f'Windows HDR capture HRESULT 0x{result & 0xffffffff:08x}')


def query_interface(obj, iid):
    result = P()
    query = method(obj, 0, HRESULT, P, ct.POINTER(P))
    check(query(obj, ct.cast(ct.c_char_p(iid), P), ct.byref(result)))
    return result


def release(obj):
    if obj:
        method(obj, 2, U)(obj)


class HdrCapture:
    """Polled and closed on the same capture worker that owns the D3D context."""
    def __init__(self, hwnd, options):
        self.device, self.context, self.staging = P(), P(), P()
        self.apartment = False
        self.pool = self.session = self.bridge = None
        self.staging_size = None
        try:
            init_apartment(ApartmentType.MULTI_THREADED)
            self.apartment = True
            create = ct.windll.d3d11.D3D11CreateDevice
            create.argtypes = (P, U, P, U, P, U, U, ct.POINTER(P), ct.POINTER(U), ct.POINTER(P))
            create.restype = HRESULT
            # Hardware device, BGRA interop support, D3D11_SDK_VERSION.
            check(create(None, 1, None, 0x20, None, 0, 7, ct.byref(self.device), None, ct.byref(self.context)))
            dxgi = query_interface(self.device, DXGI_DEVICE)
            try:
                self.bridge = create_direct3d11_device_from_dxgi_device(dxgi.value)
            finally:
                release(dxgi)
            item = create_for_window(hwnd)
            self.size = item.size.width, item.size.height
            self.pool = Direct3D11CaptureFramePool.create_free_threaded(self.bridge, RGBA16_FLOAT, 2, self.size)
            self.session = self.pool.create_capture_session(item)
            for option, prop in (('cursor_capture', 'is_cursor_capture_enabled'), ('draw_border', 'is_border_required')):
                if options[option] is not None:
                    try:
                        setattr(self.session, prop, options[option])
                    except (AttributeError, OSError):
                        pass  # Windows version or permissions require its default.
            self.session.start_capture()
        except Exception:
            self.stop()
            raise

    def read(self):
        frame = self.pool.try_get_next_frame()
        if frame is None:
            return None
        with frame:
            size = frame.content_size.width, frame.content_size.height
            if size == self.size:
                return self.pixels(frame.surface, size)
        if min(size) > 0:
            self.pool.recreate(self.bridge, RGBA16_FLOAT, 2, size)
            self.size = size
        return None

    def pixels(self, surface, size):
        dxgi = P(get_dxgi_surface_from_object(surface))
        try:
            texture = query_interface(dxgi, D3D11_TEXTURE_2D)
            try:
                desc = TextureDesc()
                # ID3D11Texture2D::GetDesc
                method(texture, 10, None, ct.POINTER(TextureDesc))(texture, ct.byref(desc))
                if desc.format != 10:
                    raise OSError(f'Unexpected HDR capture pixel format {desc.format}')
                extent = desc.width, desc.height
                if extent != self.staging_size:
                    # ID3D11Device::CreateTexture2D, with CPU-read staging usage.
                    desc.usage, desc.bind_flags, desc.cpu_access, desc.misc_flags = 3, 0, 0x20000, 0
                    staging = P()
                    check(method(self.device, 5, HRESULT, ct.POINTER(TextureDesc), P, ct.POINTER(P))(
                        self.device, ct.byref(desc), None, ct.byref(staging)))
                    release(self.staging)
                    self.staging, self.staging_size = staging, extent
                # ID3D11DeviceContext::CopyResource, Map, Unmap
                method(self.context, 47, None, P, P)(self.context, self.staging, texture)
                mapped = MappedResource()
                check(method(self.context, 14, HRESULT, P, U, U, U, ct.POINTER(MappedResource))(
                    self.context, self.staging, 0, 1, 0, ct.byref(mapped)))
                try:
                    width, height = size
                    if width > desc.width or height > desc.height or mapped.row_pitch < width * 8:
                        return None
                    raw = (ct.c_ubyte * (height * mapped.row_pitch)).from_address(mapped.data)
                    return np.ndarray((height, width, 4), dtype='<f2', buffer=raw,
                                      strides=(mapped.row_pitch, 8, 2)).copy()
                finally:
                    method(self.context, 15, None, P, U)(self.context, self.staging, 0)
            finally:
                release(texture)
        finally:
            release(dxgi)

    def stop(self):
        for handle in (self.session, self.pool, self.bridge):
            if handle is not None:
                try:
                    handle.close()
                except (AttributeError, OSError):
                    pass
        self.session = self.pool = self.bridge = None
        for pointer in (self.staging, self.context, self.device):
            release(pointer)
        self.staging, self.context, self.device = P(), P(), P()
        if self.apartment:
            uninit_apartment()
            self.apartment = False

#!/usr/bin/env python3
"""ChocTurret: reset the Kinect V1's USB connection (the software version of unplugging it).

On macOS the Kinect can come back in a bad state after a program has used it, and the next
start fails with "send_cmd: ... failed". start_kinect() retries the open a few times and only then
USB-resets it (macOS drops and re-detects the camera, motor and audio parts). If it's still stuck,
unplug its 12 V power and USB for ~30 s.

Run on its own:      .venv/bin/python software/kinect/kinect_reset.py
Or from a script:    from kinect_reset import reset_kinect, start_kinect
"""

import ctypes
import ctypes.util
import sys
import time

KINECT_VENDOR = 0x045E  # Microsoft
KINECT_PRODUCTS = {
    0x02AE: "camera", 0x02BF: "camera (Kinect for Windows)",
    0x02B0: "motor",
    0x02AD: "audio", 0x02BE: "audio (Kinect for Windows)", 0x02C3: "audio (1473)",
}
LIBUSB_ERROR_NOT_FOUND = -5   # returned when the reset worked but the device re-enumerated

_LIB_CANDIDATES = [
    "/opt/homebrew/opt/libusb/lib/libusb-1.0.0.dylib",   # Homebrew, Apple silicon
    "/usr/local/opt/libusb/lib/libusb-1.0.0.dylib",      # Homebrew, Intel
    "libusb-1.0.so.0",                                    # Linux / Raspberry Pi
]


class _DeviceDescriptor(ctypes.Structure):
    _fields_ = [("bLength", ctypes.c_uint8), ("bDescriptorType", ctypes.c_uint8),
                ("bcdUSB", ctypes.c_uint16), ("bDeviceClass", ctypes.c_uint8),
                ("bDeviceSubClass", ctypes.c_uint8), ("bDeviceProtocol", ctypes.c_uint8),
                ("bMaxPacketSize0", ctypes.c_uint8), ("idVendor", ctypes.c_uint16),
                ("idProduct", ctypes.c_uint16), ("bcdDevice", ctypes.c_uint16),
                ("iManufacturer", ctypes.c_uint8), ("iProduct", ctypes.c_uint8),
                ("iSerialNumber", ctypes.c_uint8), ("bNumConfigurations", ctypes.c_uint8)]


def _load_libusb():
    found = ctypes.util.find_library("usb-1.0")
    for path in ([found] if found else []) + _LIB_CANDIDATES:
        try:
            return ctypes.CDLL(path)
        except OSError:
            continue
    return None


def reset_kinect(verbose=True):
    """USB-reset every Kinect part found. Returns the list of parts reset."""
    lib = _load_libusb()
    if lib is None:
        if verbose:
            print("kinect_reset: libusb not found (brew install libusb)")
        return []
    lib.libusb_init.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
    lib.libusb_get_device_list.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))]
    lib.libusb_get_device_list.restype = ctypes.c_ssize_t
    lib.libusb_get_device_descriptor.argtypes = [ctypes.c_void_p, ctypes.POINTER(_DeviceDescriptor)]
    lib.libusb_open.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    lib.libusb_reset_device.argtypes = [ctypes.c_void_p]
    lib.libusb_close.argtypes = [ctypes.c_void_p]
    lib.libusb_free_device_list.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_int]
    lib.libusb_exit.argtypes = [ctypes.c_void_p]

    ctx = ctypes.c_void_p()
    if lib.libusb_init(ctypes.byref(ctx)) != 0:
        if verbose:
            print("kinect_reset: libusb_init failed")
        return []
    reset = []
    devs = ctypes.POINTER(ctypes.c_void_p)()
    n = lib.libusb_get_device_list(ctx, ctypes.byref(devs))
    try:
        # camera first: that's the part that gets stuck
        found = []
        for i in range(max(n, 0)):
            d = _DeviceDescriptor()
            if lib.libusb_get_device_descriptor(devs[i], ctypes.byref(d)) != 0:
                continue
            if d.idVendor == KINECT_VENDOR and d.idProduct in KINECT_PRODUCTS:
                found.append((0 if "camera" in KINECT_PRODUCTS[d.idProduct] else 1, devs[i], d.idProduct))
        for _, dev, pid in sorted(found, key=lambda f: f[0]):
            name = KINECT_PRODUCTS[pid]
            h = ctypes.c_void_p()
            rc = lib.libusb_open(dev, ctypes.byref(h))
            if rc != 0:
                if verbose:
                    print(f"kinect_reset: couldn't open Kinect {name} (error {rc}); is another program using it?")
                continue
            rc = lib.libusb_reset_device(h)
            if rc in (0, LIBUSB_ERROR_NOT_FOUND):
                reset.append(name)
            elif verbose:
                print(f"kinect_reset: reset of Kinect {name} failed (error {rc})")
            if rc != LIBUSB_ERROR_NOT_FOUND:
                lib.libusb_close(h)
    finally:
        if n > 0:
            lib.libusb_free_device_list(devs, 1)
        lib.libusb_exit(ctx)
    if verbose:
        print("kinect_reset:", ("reset " + ", ".join(reset)) if reset else "no Kinect parts reset")
    return reset


def kinect_present():
    """True if macOS currently lists the Kinect's camera on USB."""
    lib = _load_libusb()
    if lib is None:
        return True          # can't tell; assume yes
    lib.libusb_init.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
    lib.libusb_get_device_list.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))]
    lib.libusb_get_device_list.restype = ctypes.c_ssize_t
    lib.libusb_get_device_descriptor.argtypes = [ctypes.c_void_p, ctypes.POINTER(_DeviceDescriptor)]
    lib.libusb_free_device_list.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_int]
    lib.libusb_exit.argtypes = [ctypes.c_void_p]
    ctx = ctypes.c_void_p()
    if lib.libusb_init(ctypes.byref(ctx)) != 0:
        return True
    devs = ctypes.POINTER(ctypes.c_void_p)()
    n = lib.libusb_get_device_list(ctx, ctypes.byref(devs))
    found = False
    for i in range(max(n, 0)):
        d = _DeviceDescriptor()
        if (lib.libusb_get_device_descriptor(devs[i], ctypes.byref(d)) == 0 and d.idVendor == KINECT_VENDOR
                and "camera" in KINECT_PRODUCTS.get(d.idProduct, "")):
            found = True
    if n > 0:
        lib.libusb_free_device_list(devs, 1)
    lib.libusb_exit(ctx)
    return found


def _try_open(freenect, attempts, pause_s):
    for i in range(attempts):
        if freenect.sync_get_video() is not None:
            return True
        freenect.sync_stop()                 # drop the failed session before trying again
        if i < attempts - 1:
            print(f"Kinect didn't open (attempt {i + 1} of {attempts}); trying again ...", flush=True)
            time.sleep(pause_s)
    return False


def start_kinect(freenect, attempts=4, pause_s=1.5):
    """Get the Kinect streaming. Returns True when colour frames are arriving.

    The first open after another program used the Kinect sometimes fails ("send_cmd: Bad cmd ...")
    and a plain second try works, so retry a few times first. Only if that fails, USB-reset it and
    wait until macOS has found it again before the last tries.
    """
    if _try_open(freenect, attempts, pause_s):
        return True
    print("Kinect still not responding: resetting its USB connection ...", flush=True)
    if not reset_kinect():
        return False
    t0 = time.time()
    time.sleep(2.0)
    while not kinect_present() and time.time() - t0 < 15:
        time.sleep(0.5)                      # wait for macOS to re-detect it
    time.sleep(2.0)
    return _try_open(freenect, 3, 2.0)


def release_kinect(freenect, reset=False):
    """Stop streaming and release the Kinect.

    (A USB reset on every quit was tried on 21 Dec 2026 and seemed to leave the Kinect in a bad
    state, so it's off by default. Run this file by hand if the Kinect is stuck.)
    """
    freenect.sync_stop()
    if reset:
        time.sleep(0.2)
        reset_kinect(verbose=False)


if __name__ == "__main__":
    parts = reset_kinect()
    if parts:
        print("Done. Wait ~3 s for the Kinect to reconnect before starting a program.")
    sys.exit(0 if parts else 1)

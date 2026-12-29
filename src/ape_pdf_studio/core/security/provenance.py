"""Propagate only the Windows security zone, never source/referrer URLs."""
from __future__ import annotations

import errno
import os
from pathlib import Path
import re


def _volume_lacks_named_streams(path: Path) -> bool:
    import ctypes
    from ctypes import wintypes
    import msvcrt

    query = ctypes.WinDLL("kernel32").GetVolumeInformationByHandleW
    query.argtypes = (
        wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.LPDWORD,
        wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPWSTR, wintypes.DWORD,
    )
    query.restype = wintypes.BOOL
    flags = wintypes.DWORD()
    file_named_streams = 0x00040000
    with path.open("rb") as file:
        handle = msvcrt.get_osfhandle(file.fileno())
        known = query(handle, None, 0, None, None, ctypes.byref(flags), None, 0)
    return bool(known) and not (flags.value & file_named_streams)


def read_zone(path):
    if os.name != "nt":
        return None
    path = Path(path)
    try:
        with Path(str(path)+":Zone.Identifier").open("rb") as stream:
            data = stream.read(4097)
    except FileNotFoundError:
        return None
    except OSError as exc:
        # FAT volumes may reject the stream path with EINVAL even though the PDF is readable.
        if exc.errno in (errno.EINVAL, errno.ENOTSUP) and _volume_lacks_named_streams(path):
            return None
        raise
    if len(data) > 4096:
        return 3  # Do not silently strip an unrecognised provenance marker.
    match = re.search(rb"(?im)^ZoneId\s*=\s*([0-4])\s*$", data)
    return int(match[1]) if match else 3


def propagate_zone(destination, *sources, zone=None):
    """Call on the temporary output before its atomic replacement.

    An ADS write failure propagates, leaving the existing destination intact.
    Filesystems without ADS can still save files without an incoming zone.
    """
    zones = [zone for path in sources if path is not None for zone in [read_zone(path)] if zone is not None]
    if zone is not None:
        if type(zone)is not int or not 0<=zone<=4:raise ValueError('Invalid source zone')
        zones.append(zone)
    if os.name == "nt" and zones:
        Path(str(destination)+":Zone.Identifier").write_text(
            f"[ZoneTransfer]\r\nZoneId={max(zones)}\r\n", encoding="ascii")


"""MANUS Core 3.1.1 DLL -> UDP JSON, using Python 3.9+ standard library only.

Structures and function signatures match the user-supplied 3.1.1 SDK headers.
This is a small custom binding, not the MANUS 3.2 Python SDK. Run on Windows x64.
"""

import argparse
import ctypes as C
import ipaddress
import json
import math
import os
from pathlib import Path
import queue
import socket
import struct
import subprocess
import sys
import threading
import time


DEFAULT_SDK = Path(os.environ["MANUS_SDK_ROOT"]).expanduser() if os.environ.get("MANUS_SDK_ROOT") else None
DEFAULT_LOG = Path(__file__).resolve().parent / "logs/manus_ergonomics_raw_311.jsonl"
DEFAULT_GLOVE_ID = 2838203984
CHANNELS_311 = [
    f"{side}Finger{finger}{joint}"
    for side in ("Left", "Right")
    for finger in ("Thumb", "Index", "Middle", "Ring", "Pinky")
    for joint in ("MCPSpread", "MCPStretch", "PIPStretch", "DIPStretch")
]


class Version(C.Structure):
    _fields_ = [("major", C.c_uint32), ("minor", C.c_uint32), ("patch", C.c_uint32),
                ("label", C.c_char * 16), ("sha", C.c_char * 16), ("tag", C.c_char * 16)]


class ManusHost(C.Structure):
    _fields_ = [("hostName", C.c_char * 256), ("ipAddress", C.c_char * 40),
                ("manusCoreVersion", Version)]


class ManusVersion(C.Structure):
    _fields_ = [("versionInfo", C.c_char * 16)]


class ManusTimestamp(C.Structure):
    _fields_ = [("time", C.c_uint64)]


class CoordinateSystemVUH(C.Structure):
    _fields_ = [("view", C.c_int), ("up", C.c_int), ("handedness", C.c_int),
                ("unitScale", C.c_float)]


class ErgonomicsData(C.Structure):
    _fields_ = [("id", C.c_uint32), ("isUserID", C.c_bool), ("data", C.c_float * 40)]


class ErgonomicsStream(C.Structure):
    _fields_ = [("publishTime", ManusTimestamp), ("data", ErgonomicsData * 32),
                ("dataCount", C.c_uint32)]


ErgonomicsCallback = C.CFUNCTYPE(None, C.POINTER(ErgonomicsStream))


def verify_layout():
    checks = {
        "Version.size": (C.sizeof(Version), 60),
        "ManusHost.size": (C.sizeof(ManusHost), 356),
        "ManusHost.version_offset": (ManusHost.manusCoreVersion.offset, 296),
        "ManusVersion.size": (C.sizeof(ManusVersion), 16),
        "CoordinateSystemVUH.size": (C.sizeof(CoordinateSystemVUH), 16),
        "ErgonomicsData.size": (C.sizeof(ErgonomicsData), 168),
        "ErgonomicsData.data_offset": (ErgonomicsData.data.offset, 8),
        "ErgonomicsStream.size": (C.sizeof(ErgonomicsStream), 5392),
        "ErgonomicsStream.data_offset": (ErgonomicsStream.data.offset, 8),
        "ErgonomicsStream.count_offset": (ErgonomicsStream.dataCount.offset, 5384),
    }
    for name, (actual, expected) in checks.items():
        if actual != expected:
            raise RuntimeError(f"ABI mismatch: {name}={actual}, expected {expected}")
    return {name: actual for name, (actual, _) in checks.items()}


ERRORS = ["Success", "Error", "InvalidArgument", "ArgumentSizeMismatch",
          "UnsupportedStringSizeEncountered", "SdkNotAvailable", "HostFinderNotAvailable",
          "DataNotAvailable", "MemoryError", "InternalError", "FunctionCalledAtWrongTime",
          "NotConnected", "ConnectionTimeout", "InvalidID", "NullPointer", "InvalidSequence",
          "NoCoordinateSystemSet", "SdkIsTerminating", "StubNullPointer", "SkeletonNotLoaded",
          "FunctionNotAvailable"]


def checked(code, operation):
    if code != 0:
        name = ERRORS[code] if 0 <= code < len(ERRORS) else "Unknown"
        raise RuntimeError(f"{operation}: SDK returned {code} ({name})")


class NativeSDK:
    def __init__(self, library):
        self.library = library
        signatures = {
            "CoreSdk_InitializeCore": [],
            "CoreSdk_ShutDown": [],
            "CoreSdk_RegisterCallbackForErgonomicsStream": [ErgonomicsCallback],
            "CoreSdk_InitializeCoordinateSystemWithVUH": [CoordinateSystemVUH, C.c_bool],
            "CoreSdk_LookForHosts": [C.c_uint32, C.c_bool],
            "CoreSdk_GetNumberOfAvailableHostsFound": [C.POINTER(C.c_uint32)],
            "CoreSdk_GetAvailableHostsFound": [C.POINTER(ManusHost), C.c_uint32],
            "CoreSdk_ConnectToHost": [ManusHost],
            "CoreSdk_GetIsConnectedToCore": [C.POINTER(C.c_bool)],
            "CoreSdk_GetVersionsAndCheckCompatibility": [C.POINTER(ManusVersion), C.POINTER(ManusVersion), C.POINTER(C.c_bool)],
            "CoreSdk_GetNumberOfAvailableGloves": [C.POINTER(C.c_uint32)],
            "CoreSdk_GetIdsOfAvailableGloves": [C.POINTER(C.c_uint32), C.c_uint32],
        }
        for name, arguments in signatures.items():
            function = getattr(library, name)
            function.argtypes = arguments
            function.restype = C.c_int
            setattr(self, name, function)

    def connected(self):
        flag = C.c_bool()
        checked(self.CoreSdk_GetIsConnectedToCore(C.byref(flag)), "Check Core connection")
        return flag.value

    def connect_local(self, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            checked(self.CoreSdk_LookForHosts(1, True), "Discover local Core")
            count = C.c_uint32()
            checked(self.CoreSdk_GetNumberOfAvailableHostsFound(C.byref(count)), "Count Core hosts")
            if not count.value:
                print("Waiting for local MANUS Core 3.1.1...", flush=True)
                time.sleep(0.5)
                continue
            if count.value > 100:
                raise RuntimeError(f"Unexpected host count: {count.value}")
            hosts = (ManusHost * count.value)()
            checked(self.CoreSdk_GetAvailableHostsFound(hosts, count.value), "Read Core hosts")
            if len(hosts) != 1:
                listing = [f"{h.hostName.decode(errors='replace')} / {h.ipAddress.decode(errors='replace')}" for h in hosts]
                raise RuntimeError(f"Multiple local Core hosts found: {listing}. Close duplicate Core instances.")
            host = hosts[0]
            v = host.manusCoreVersion
            print(f"Core host: {host.hostName.decode(errors='replace')} "
                  f"{host.ipAddress.decode(errors='replace')} v{v.major}.{v.minor}.{v.patch}", flush=True)
            if (v.major, v.minor, v.patch) != (3, 1, 1):
                raise RuntimeError("Discovered Core is not 3.1.1; check which Core is running")
            checked(self.CoreSdk_ConnectToHost(host), "Connect to local Core")
            while time.monotonic() < deadline:
                if self.connected():
                    return
                time.sleep(0.1)
            break
        raise RuntimeError("Timed out connecting to Core. Open Core 3.1.1 and confirm the glove is connected.")

    def versions(self):
        sdk_version, core_version, compatible = ManusVersion(), ManusVersion(), C.c_bool()
        checked(self.CoreSdk_GetVersionsAndCheckCompatibility(C.byref(sdk_version), C.byref(core_version),
                                                               C.byref(compatible)), "Read versions")
        sdk = sdk_version.versionInfo.decode(errors="replace")
        core = core_version.versionInfo.decode(errors="replace")
        if not compatible.value:
            raise RuntimeError(f"SDK/Core incompatible: SDK={sdk}, Core={core}")
        return sdk, core


def find_dll(root):
    root = root.expanduser().resolve()
    candidates = list(root.rglob("ManusSDK.dll")) if root.is_dir() else []
    preferred = [p for p in candidates if "SDKClient_Windows" in p.parts]
    candidates = preferred or candidates
    if len(candidates) != 1:
        raise RuntimeError(f"Expected one ManusSDK.dll beneath {root}; found {len(candidates)}. "
                           "Use --sdk-root with your extracted 3.1.1 SDK directory.")
    path = candidates[0]
    with path.open("rb") as file:
        if file.read(2) != b"MZ":
            raise RuntimeError("Not a Windows DLL")
        file.seek(0x3C)
        pe_offset = struct.unpack("<I", file.read(4))[0]
        file.seek(pe_offset)
        if file.read(4) != b"PE\0\0" or struct.unpack("<H", file.read(2))[0] != 0x8664:
            raise RuntimeError("Expected an x64 Windows DLL")
    return path


def wsl_ip(distro=None):
    command = ["wsl.exe"]
    if distro:
        command += ["--distribution", distro]
    command += ["--exec", "hostname", "-I"]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    encoding = "utf-16-le" if b"\x00" in result.stdout else "utf-8"
    output = result.stdout.decode(encoding, errors="replace").lstrip("\ufeff")
    addresses = []
    for token in output.split():
        try:
            address = ipaddress.ip_address(token)
        except ValueError:
            continue
        if address.version == 4 and not address.is_loopback and not address.is_link_local:
            addresses.append(str(address))
    if result.returncode != 0 or not addresses:
        raise RuntimeError("Cannot discover the WSL IP. Run hostname -I in your WSL terminal, "
                           "then pass --target-ip YOUR_WSL_IP.")
    print(f"WSL IP candidates: {', '.join(addresses)}; using {addresses[0]}", flush=True)
    return addresses[0]


class Collector:
    def __init__(self, glove_id):
        self.glove_id = glove_id
        self.frames = queue.Queue(maxsize=512)
        self.lock = threading.Lock()
        self.seen_ids = set()
        self.received = 0
        self.dropped = 0
        self.bad = 0
        self.last_error = ""
        self.active = True
        # Keep this object alive until AFTER CoreSdk_ShutDown returns.
        self.callback = ErgonomicsCallback(self.on_ergonomics)

    def on_ergonomics(self, pointer):
        if not self.active:
            return
        try:
            if not pointer:
                raise ValueError("Null ergonomics pointer")
            stream = pointer.contents
            if stream.dataCount > 32:
                raise ValueError(f"Invalid ergonomics dataCount={stream.dataCount}")
            for i in range(stream.dataCount):
                item = stream.data[i]
                if item.isUserID:
                    continue
                with self.lock:
                    self.seen_ids.add(int(item.id))
                if item.id != self.glove_id:
                    continue
                values = [float(value) for value in item.data]
                if not all(math.isfinite(value) for value in values):
                    raise ValueError("Non-finite ergonomics value")
                # Copy all values while the SDK still owns a valid callback
                # buffer. publishTime is opaque; it is NOT a nanosecond clock.
                packet = {"timestamp_ns": time.time_ns(), "id": int(item.id),
                          "isUserID": False, "data": values,
                          "sdk_publish_time_raw": int(stream.publishTime.time),
                          "sdk_version": "3.1.1", "ergonomics_schema": "manus_3_1_1_native40"}
                with self.lock:
                    self.received += 1
                try:
                    self.frames.put_nowait(packet)
                except queue.Full:
                    try:
                        self.frames.get_nowait()
                        with self.lock:
                            self.dropped += 1
                    except queue.Empty:
                        pass  # The main thread already drained the queue.
                    try:
                        self.frames.put_nowait(packet)
                    except queue.Full:
                        with self.lock:
                            self.dropped += 1
        except Exception as exc:
            with self.lock:
                self.bad += 1
                self.last_error = str(exc)

    def snapshot(self):
        with self.lock:
            return dict(received=self.received, dropped=self.dropped, bad=self.bad,
                        seen_ids=sorted(self.seen_ids), last_error=self.last_error)


def encode_packet(packet):
    return json.dumps(packet, separators=(",", ":"), allow_nan=False).encode("utf-8")


def drain_frames(collector, log):
    latest = None
    for _ in range(512):
        try:
            packet = collector.frames.get_nowait()
        except queue.Empty:
            break
        latest = encode_packet(packet)
        if log:
            log.write(latest.decode("utf-8") + "\n")
    return latest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-root", type=Path, default=DEFAULT_SDK, required=DEFAULT_SDK is None)
    parser.add_argument("--target-ip", help="WSL IPv4; otherwise discovered with wsl.exe")
    parser.add_argument("--wsl-distro", help="Optional WSL distribution name")
    parser.add_argument("--port", type=int, default=5005)
    parser.add_argument("--glove-id", type=int, default=DEFAULT_GLOVE_ID)
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG)
    parser.add_argument("--no-log", action="store_true")
    parser.add_argument("--connect-timeout", type=float, default=30)
    parser.add_argument("--seconds", type=float, default=0, help="Stream duration; 0=until Ctrl+C")
    parser.add_argument("--check", action="store_true", help="Check DLL and ABI, without connecting")
    args = parser.parse_args()
    if sys.platform != "win32" or C.sizeof(C.c_void_p) != 8:
        raise RuntimeError("Run this sender in Windows with 64-bit Python 3.9 or later, not in WSL.")
    if sys.version_info < (3, 9):
        raise RuntimeError("Python 3.9 or later is required")
    if not 0 < args.port < 65536 or not 0 < args.glove_id < 2**32 or args.connect_timeout <= 0:
        raise ValueError("Invalid port, glove ID, or connection timeout")
    layout = verify_layout()
    path = find_dll(args.sdk_root)
    print(f"Python: {sys.executable} ({struct.calcsize('P')*8}-bit)", flush=True)
    print(f"DLL: {path}", flush=True)
    # This is a small cdecl C ABI binding. It never imports or installs the
    # 3.2 Python package, and does not replace DLLs in either SDK folder.
    search_handle = os.add_dll_directory(str(path.parent))
    try:
        sdk = NativeSDK(C.CDLL(str(path)))
    except (OSError, AttributeError) as exc:
        search_handle.close()
        raise RuntimeError(f"Cannot load/bind the 3.1.1 DLL: {exc}. "
                           "If the DLL exists, Windows may be missing a dependency. Send this full error.") from exc
    print(f"ABI checks passed: ErgonomicsData={layout['ErgonomicsData.size']}, "
          f"ErgonomicsStream={layout['ErgonomicsStream.size']} bytes", flush=True)
    if args.check:
        search_handle.close()
        print("PASS: DLL loaded and required C API exports found. Core/glove streaming was not tested.")
        return
    initialized = False
    collector = Collector(args.glove_id)
    log = None
    sock = None
    sent = 0
    try:
        target = args.target_ip or wsl_ip(args.wsl_distro)
        ipaddress.IPv4Address(target)
        destination = (target, args.port)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if not args.no_log:
            args.log.parent.mkdir(parents=True, exist_ok=True)
            log = args.log.open("a", encoding="utf-8")
            print(f"Raw JSONL (append): {args.log}", flush=True)
        checked(sdk.CoreSdk_InitializeCore(), "Initialize SDK")
        initialized = True
        checked(sdk.CoreSdk_RegisterCallbackForErgonomicsStream(collector.callback), "Register ergonomics callback")
        # Same VUH convention as the supplied SDKMinimalClient.cpp:
        # XFromViewer=3, PositiveZ=6, Side_Right=2, meter scale=1.
        coordinate = CoordinateSystemVUH(3, 6, 2, 1.0)
        checked(sdk.CoreSdk_InitializeCoordinateSystemWithVUH(coordinate, True), "Initialize coordinates")
        sdk.connect_local(args.connect_timeout)
        sdk_version, core_version = sdk.versions()
        print(f"Connected. SDK={sdk_version}, Core={core_version}", flush=True)
        count = C.c_uint32()
        code = sdk.CoreSdk_GetNumberOfAvailableGloves(C.byref(count))
        if code == 0 and 0 < count.value <= 32:
            ids = (C.c_uint32 * count.value)()
            if sdk.CoreSdk_GetIdsOfAvailableGloves(ids, count.value) == 0:
                print(f"Available glove IDs: {list(ids)}", flush=True)
        print(f"Sending glove {args.glove_id} -> UDP {target}:{args.port}; Ctrl+C exits.", flush=True)
        print("Native 3.1.1 thumb channels: MCPSpread, MCPStretch, PIPStretch, DIPStretch.", flush=True)
        started = previous_report = time.monotonic()
        previous_sent = 0
        latest = None
        while args.seconds <= 0 or time.monotonic() - started < args.seconds:
            payload = drain_frames(collector, log)
            if payload is not None:
                # Preserve pending raw frames in JSONL; only the newest frame
                # is sent after a backlog, keeping teleoperation responsive.
                sock.sendto(payload, destination)
                sent += 1
                latest = json.loads(payload)
            now = time.monotonic()
            if now - previous_report >= 1:
                status = collector.snapshot()
                hz = (sent-previous_sent)/(now-previous_report)
                print(f"received={status['received']} UDP_sent={sent} ({hz:.0f}/s) "
                      f"queue_dropped={status['dropped']} bad={status['bad']} "
                      f"seen_glove_ids={status['seen_ids']}", flush=True)
                if latest:
                    print("thumb_native[0:4]=" + str([round(v, 1) for v in latest["data"][:4]]), flush=True)
                if status["last_error"]:
                    print("Last callback error: " + status["last_error"], flush=True)
                if status["received"] == 0:
                    print("Waiting for selected glove ergonomics; check Core, glove ID and SDK access.", flush=True)
                if log:
                    log.flush()
                if not sdk.connected():
                    raise RuntimeError("Core disconnected. Reconnect the glove/Core, then restart this sender.")
                previous_report, previous_sent = now, sent
            time.sleep(0.002)
    finally:
        collector.active = False
        if initialized:
            # Do not release the callback or DLL while SDK worker threads can
            # still call Python. ShutDown joins the SDK's background activity.
            code = sdk.CoreSdk_ShutDown()
            if code:
                print(f"CoreSdk_ShutDown returned {code}", flush=True)
        if log:
            drain_frames(collector, log)
            log.close()
        if sock:
            sock.close()
        search_handle.close()
        print(f"Stopped. {collector.snapshot()}, UDP_sent={sent}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Exited.")
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)

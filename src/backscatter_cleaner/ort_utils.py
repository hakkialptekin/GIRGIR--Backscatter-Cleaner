"""Unified ONNX Runtime session creation with safe Windows DirectML GPU acceleration."""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path
from typing import Optional

_DXGI_ADAPTER_FLAG_SOFTWARE = 0x2
_IDXGIFACTORY1_GUID = "{770aae78-f26f-4dba-a829-253c83d1b387}"
_MIN_DML_DEDICATED_VRAM_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB (skips 128–512 MB integrated GPUs)


def _is_cpu_forced() -> bool:
    for var in ("GIRGIR_FORCE_CPU", "BACKSCATTER_FORCE_CPU"):
        if os.environ.get(var, "").strip().lower() in ("1", "true", "yes", "on"):
            return True
    return False


def _allow_dml_igpu() -> bool:
    return os.environ.get("GIRGIR_DML_ALLOW_IGPU", "").strip().lower() in ("1", "true", "yes", "on")


def _select_dml_adapter(
    adapters: list[tuple[int, str, int, int]],
    *,
    allow_igpu: bool = False,
) -> Optional[tuple[int, str]]:
    """Pick the best hardware DirectML GPU from (index, name, vram_bytes, flags).

    Skips software/WARP adapters and, unless allow_igpu=True, integrated GPUs
    with less than 2 GiB dedicated VRAM (which share memory/queues with WebView2
    and stall during DirectML HLSL shader compilation).
    """
    best: Optional[tuple[int, int, str]] = None  # (vram_bytes, -index, name)
    for idx, raw_name, vram, flags in adapters:
        name = str(raw_name).strip()
        if not name:
            continue
        is_software = bool(flags & _DXGI_ADAPTER_FLAG_SOFTWARE) or (
            "microsoft basic render driver" in name.lower()
        )
        if is_software:
            continue
        if not allow_igpu and int(vram) < _MIN_DML_DEDICATED_VRAM_BYTES:
            continue
        cand = (int(vram), -int(idx), name)
        if best is None or cand > best:
            best = cand

    if best is None:
        return None
    return (-best[1], best[2])


def _enumerate_windows_dxgi_adapters() -> list[tuple[int, str, int, int]]:
    """Enumerate DXGI adapters on Windows as (index, description, dedicated_vram_bytes, flags)."""
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

            @classmethod
            def from_str(cls, s: str) -> "_GUID":
                u = uuid.UUID(s)
                return cls(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8)(*u.bytes[8:]))

        class _LUID(ctypes.Structure):
            _fields_ = [
                ("LowPart", wintypes.DWORD),
                ("HighPart", wintypes.LONG),
            ]

        class _DXGI_ADAPTER_DESC1(ctypes.Structure):
            _fields_ = [
                ("Description", wintypes.WCHAR * 128),
                ("VendorId", wintypes.UINT),
                ("DeviceId", wintypes.UINT),
                ("SubSysId", wintypes.UINT),
                ("Revision", wintypes.UINT),
                ("DedicatedVideoMemory", ctypes.c_size_t),
                ("DedicatedSystemMemory", ctypes.c_size_t),
                ("SharedSystemMemory", ctypes.c_size_t),
                ("AdapterLuid", _LUID),
                ("Flags", wintypes.UINT),
            ]

        dxgi = ctypes.windll.dxgi
        iid = _GUID.from_str(_IDXGIFACTORY1_GUID)
        factory = ctypes.c_void_p()
        dxgi.CreateDXGIFactory1.argtypes = [ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
        dxgi.CreateDXGIFactory1.restype = ctypes.c_long

        if dxgi.CreateDXGIFactory1(ctypes.byref(iid), ctypes.byref(factory)) != 0 or not factory.value:
            return []

        results: list[tuple[int, str, int, int]] = []
        release_factory = None
        try:
            vtbl = ctypes.cast(
                ctypes.cast(factory, ctypes.POINTER(ctypes.c_void_p)).contents.value,
                ctypes.POINTER(ctypes.c_void_p),
            )
            release_factory = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(vtbl[2])
            enum_adapters1 = ctypes.WINFUNCTYPE(
                ctypes.c_long,
                ctypes.c_void_p,
                wintypes.UINT,
                ctypes.POINTER(ctypes.c_void_p),
            )(vtbl[12])

            idx = 0
            while True:
                adapter = ctypes.c_void_p()
                if enum_adapters1(factory, idx, ctypes.byref(adapter)) != 0 or not adapter.value:
                    break
                release_adapter = None
                try:
                    avtbl = ctypes.cast(
                        ctypes.cast(adapter, ctypes.POINTER(ctypes.c_void_p)).contents.value,
                        ctypes.POINTER(ctypes.c_void_p),
                    )
                    release_adapter = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(avtbl[2])
                    get_desc1 = ctypes.WINFUNCTYPE(
                        ctypes.c_long,
                        ctypes.c_void_p,
                        ctypes.POINTER(_DXGI_ADAPTER_DESC1),
                    )(avtbl[10])

                    desc = _DXGI_ADAPTER_DESC1()
                    if get_desc1(adapter, ctypes.byref(desc)) == 0:
                        results.append(
                            (
                                idx,
                                str(desc.Description).strip(),
                                int(desc.DedicatedVideoMemory),
                                int(desc.Flags),
                            )
                        )
                finally:
                    if release_adapter is not None and adapter.value:
                        release_adapter(adapter)
                idx += 1
        finally:
            if release_factory is not None and factory.value:
                release_factory(factory)

        return results
    except Exception:
        return []


def _find_windows_dml_device() -> Optional[tuple[int, str]]:
    """Return (device_id, adapter_name) for the best discrete DXGI GPU on Windows, else None.

    Filters out software/WARP adapters (e.g. Microsoft Basic Render Driver on CI VMs)
    and low-VRAM integrated GPUs (< 2 GiB dedicated VRAM) unless GIRGIR_DML_ALLOW_IGPU=1.
    """
    return _select_dml_adapter(
        _enumerate_windows_dxgi_adapters(),
        allow_igpu=_allow_dml_igpu(),
    )


def _build_provider_candidates(
    avail: list[str],
    *,
    prefer_gpu: bool,
) -> tuple[list, dict[str, str]]:
    """Build ordered ORT provider list and mapping from provider name to friendly device name."""
    if not prefer_gpu or _is_cpu_forced():
        return ["CPUExecutionProvider"], {"CPUExecutionProvider": "CPU"}

    providers: list = []
    device_names: dict[str, str] = {"CPUExecutionProvider": "CPU"}

    if "CUDAExecutionProvider" in avail:
        providers.append("CUDAExecutionProvider")
        device_names["CUDAExecutionProvider"] = "CUDA GPU"

    if "DmlExecutionProvider" in avail:
        dml_dev = _find_windows_dml_device()
        if dml_dev is not None:
            dml_id, dml_name = dml_dev
            providers.append(("DmlExecutionProvider", {"device_id": dml_id}))
            device_names["DmlExecutionProvider"] = dml_name

    if "OpenVINOExecutionProvider" in avail:
        providers.append("OpenVINOExecutionProvider")
        device_names["OpenVINOExecutionProvider"] = "OpenVINO"

    if "CoreMLExecutionProvider" in avail:
        providers.append("CoreMLExecutionProvider")
        device_names["CoreMLExecutionProvider"] = "CoreML"

    providers.append("CPUExecutionProvider")
    return providers, device_names


def get_ort_acceleration_info() -> dict:
    """Inspect available ONNX Runtime providers and active hardware acceleration target."""
    try:
        import onnxruntime as ort

        avail = list(ort.get_available_providers())
    except Exception:
        return {
            "provider": "CPUExecutionProvider",
            "gpu_active": False,
            "device_name": "CPU",
            "available_providers": [],
        }

    providers, device_names = _build_provider_candidates(avail, prefer_gpu=True)
    primary = providers[0]
    prov_name = primary[0] if isinstance(primary, tuple) else str(primary)
    gpu_active = prov_name != "CPUExecutionProvider"
    return {
        "provider": prov_name,
        "gpu_active": gpu_active,
        "device_name": device_names.get(prov_name, "CPU"),
        "available_providers": avail,
    }


def _configure_cpu_options(sess_opts, cpu_threads_cap: int) -> None:
    sess_opts.enable_mem_pattern = True
    sess_opts.enable_cpu_mem_arena = True
    n_cpu = os.cpu_count() or 4
    sess_opts.inter_op_num_threads = 1
    sess_opts.intra_op_num_threads = (
        max(1, min(cpu_threads_cap, n_cpu // 2)) if n_cpu > 4 else max(1, n_cpu - 1)
    )
    try:
        sess_opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    except Exception:
        pass


def create_cpu_ort_session(
    model_path: Path | str,
    *,
    cpu_threads_cap: int = 8,
):
    """Create a tuned CPU-only ONNX Runtime InferenceSession."""
    import onnxruntime as ort

    sess_opts = ort.SessionOptions()
    sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    _configure_cpu_options(sess_opts, cpu_threads_cap)
    return ort.InferenceSession(
        str(model_path),
        sess_options=sess_opts,
        providers=["CPUExecutionProvider"],
    )


def create_ort_session(
    model_path: Path | str,
    *,
    cpu_threads_cap: int = 8,
    prefer_gpu: bool = True,
) -> tuple[object, str, str]:
    """Create an ONNX Runtime InferenceSession with safe GPU-to-CPU fallback.

    Returns (session, active_provider_name, friendly_device_name).
    """
    import onnxruntime as ort

    avail = list(ort.get_available_providers())
    providers, device_names = _build_provider_candidates(avail, prefer_gpu=prefer_gpu)
    provider_keys = [p[0] if isinstance(p, tuple) else str(p) for p in providers]

    if provider_keys[0] == "CPUExecutionProvider":
        return create_cpu_ort_session(model_path, cpu_threads_cap=cpu_threads_cap), "CPUExecutionProvider", "CPU"

    try:
        sess_opts = ort.SessionOptions()
        sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        if "DmlExecutionProvider" in provider_keys:
            # DirectML requires sequential execution and disabled memory pattern optimization.
            sess_opts.enable_mem_pattern = False
            sess_opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        else:
            _configure_cpu_options(sess_opts, cpu_threads_cap)

        sess = ort.InferenceSession(
            str(model_path),
            sess_options=sess_opts,
            providers=providers,
        )
        active = sess.get_providers()[0]
        return sess, active, device_names.get(active, active)
    except Exception:
        cpu_sess = create_cpu_ort_session(model_path, cpu_threads_cap=cpu_threads_cap)
        return cpu_sess, "CPUExecutionProvider", "CPU"

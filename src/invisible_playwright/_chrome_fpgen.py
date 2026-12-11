"""Coherent Chrome CAMOU_CONFIG generator powered by fpgen (zero camoucore dependency)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

_CHROME_FULL_VERSION = "158.0.8127.36"
_CHROME_MILESTONE = 158

_ESSENTIAL_FONTS: Dict[str, List[str]] = {
    "win": [
        "Andale Mono", "Arial", "Arial Black", "Calibri", "Cambria", "Cambria Math",
        "Comic Sans MS", "Consolas", "Courier New", "Georgia", "Impact",
        "Noto Color Emoji", "Segoe UI", "Segoe UI Emoji", "Segoe UI Light",
        "Segoe UI Semibold", "Segoe UI Symbol", "Tahoma", "Times New Roman",
        "Trebuchet MS", "Verdana", "Webdings",
    ],
    "mac": [
        "Arial", "Courier", "Courier New", "Geneva", "Georgia", "Helvetica",
        "Helvetica Neue", "Menlo", "Monaco", "Apple Color Emoji", "Times",
        "Times New Roman", "Trebuchet MS", "Verdana",
    ],
    "lin": [
        "DejaVu Sans", "DejaVu Sans Mono", "DejaVu Serif", "Liberation Mono",
        "Liberation Sans", "Liberation Serif", "Noto Color Emoji", "Noto Sans",
        "Noto Serif",
    ],
}

_WIN_DEFAULT_VOICES: List[str] = [
    "Microsoft David - English (United States)|en-US|Microsoft David - English (United States)|1|1",
    "Microsoft Zira - English (United States)|en-US|Microsoft Zira - English (United States)|1|0",
    "Microsoft Mark - English (United States)|en-US|Microsoft Mark - English (United States)|1|0",
]

_MAC_DEFAULT_VOICES: List[str] = [
    "Samantha|en-US|Samantha|1|1",
    "Alex|en-US|Alex|1|0",
    "Google US English|en-US|Google US English|0|0",
]

_LIMIT_PREFIXES = ("MAX_", "MIN_", "ALIASED_")
_LIMITS = frozenset({"SUBPIXEL_BITS", "UNIFORM_BUFFER_OFFSET_ALIGNMENT"})
_EXTENSION_SUFFIXES = ("_EXT", "_WEBGL", "_OES")

_CODEC_NAMES = {
    "avc1": "h264", "avc3": "h264", "vp8": "vp8", "vp09": "vp9",
    "av01": "av1", "hev1": "hevc", "hvc1": "hevc",
}

_RTC_DECODE_FORMATS = {
    "h264": [
        "H264|level-asymmetry-allowed=1;packetization-mode=1;profile-level-id=64001f",
        "H264|level-asymmetry-allowed=1;packetization-mode=0;profile-level-id=64001f",
    ],
    "hevc": [
        "H265|level-id=180;profile-id=1;tier-flag=0;tx-mode=SRST",
        "H265|level-id=180;profile-id=2;tier-flag=0;tx-mode=SRST",
    ],
}


def _is_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _webgl_params(ctx: Any) -> Dict[str, Any]:
    params = ctx.get("params") if isinstance(ctx, dict) else None
    if not isinstance(params, dict):
        return {}
    out: Dict[str, Any] = {}
    for pname, entry in params.items():
        if not str(pname).isdigit() or not isinstance(entry, dict):
            continue
        name = entry.get("name") or ""
        if name.endswith(_EXTENSION_SUFFIXES) or not (name.startswith(_LIMIT_PREFIXES) or name in _LIMITS):
            continue
        val = entry.get("value")
        if entry.get("type") == "Number" and _is_num(val):
            out[str(pname)] = val
        elif (
            entry.get("type") in ("Float32Array", "Int32Array")
            and isinstance(val, list)
            and 2 <= len(val) <= 4
            and all(_is_num(x) for x in val)
        ):
            out[str(pname)] = list(val)
    return out


def _pack_voices(voices: Any, include_network: bool = True) -> Optional[List[str]]:
    if not isinstance(voices, list):
        return None
    packed: List[str] = []
    for v in voices:
        if not isinstance(v, dict) or not v.get("name") or not v.get("lang"):
            continue
        if not include_network and not v.get("localService"):
            continue
        uri = v.get("voiceURI") or v["name"]
        if any("|" in str(x) for x in (v["name"], v["lang"], uri)):
            continue
        packed.append(
            f"{v['name']}|{v['lang']}|{uri}|{'1' if v.get('localService') else '0'}|{'1' if v.get('default') else '0'}"
        )
    return packed or None


def _pack_codecs(fp: Dict[str, Any], os_key: str) -> Dict[str, List[str]]:
    decoders = (fp.get("mediaDecoderSupport") or {}).get("video")
    codecs = ((fp.get("rtcCapabilities") or {}).get("video") or {}).get("codecs")
    if not isinstance(decoders, dict) or not isinstance(codecs, list):
        return {}
    decoded = sorted({
        _CODEC_NAMES[c.split(".", 1)[0]]
        for c, cfgs in decoders.items()
        if c.split(".", 1)[0] in _CODEC_NAMES
        and isinstance(cfgs, list)
        and {"hardwareAcceleration": "prefer-hardware"} in cfgs
    })
    enc_formats: List[str] = []
    encoded = set()
    for c in codecs:
        name = str(c.get("mimeType", "")).removeprefix("video/")
        fmtp = c.get("sdpFmtpLine", "")
        if name == "H265" or (name == "H264" and "profile-level-id=64" in fmtp):
            enc_formats.append(f"{name}|{fmtp}")
            encoded.add("hevc" if name == "H265" else "h264")
    if os_key in ("win", "mac"):
        encoded.add("aac")
    return {
        "media:platformDecoders": decoded,
        "media:platformEncoders": sorted(encoded),
        "media:rtcEncodeFormats": enc_formats,
        "media:rtcDecodeFormats": [f for c in decoded for f in _RTC_DECODE_FORMATS.get(c, [])],
    }


def _pack_webgpu(gpu_info: Any, renderer: Optional[str], os_key: str) -> Dict[str, Any]:
    if not isinstance(gpu_info, dict):
        return {}
    cfg: Dict[str, Any] = {}
    if os_key != "lin" and gpu_info.get("preferredCanvasFormat") in ("bgra8unorm", "rgba8unorm"):
        cfg["webGpu:preferredCanvasFormat"] = gpu_info["preferredCanvasFormat"]
    if not renderer or gpu_info.get("unmaskedRenderer") != renderer:
        return cfg
    adapter = gpu_info.get("adapter")
    default = adapter.get("default") if isinstance(adapter, dict) else None
    info = default.get("info") if isinstance(default, dict) else None
    if not isinstance(info, dict):
        return cfg
    for k in ("vendor", "architecture", "device"):
        if isinstance(info.get(k), str):
            cfg[f"webGpu:{k}"] = info[k]
    for k in ("subgroupMinSize", "subgroupMaxSize"):
        if isinstance(info.get(k), int) and not isinstance(info.get(k), bool) and info[k] >= 0:
            cfg[f"webGpu:{k}"] = info[k]
    features = default.get("features")
    if isinstance(features, list) and all(isinstance(f, str) for f in features):
        cfg["webGpu:features"] = features
    limits = default.get("limits")
    if isinstance(limits, dict):
        numeric = {k: v for k, v in limits.items() if isinstance(v, int) and not isinstance(v, bool)}
        if numeric:
            cfg["webGpu:limits"] = numeric
    return cfg


def _draw_coherent_fp(fpgen_os: str, renderer_re: str) -> Optional[Dict[str, Any]]:
    import fpgen
    best: Optional[Dict[str, Any]] = None
    best_with_wgl: Optional[Dict[str, Any]] = None
    for _ in range(25):
        fp = fpgen.generate(browser="chrome", os=fpgen_os)
        gpu = fp.get("gpu") or {}
        renderer = gpu.get("renderer") or ""
        if not renderer or not re.search(renderer_re, renderer, re.I):
            continue
        if any(s in renderer.lower() for s in ("swiftshader", "llvmpipe", "basic render")):
            continue
        best = fp
        w1 = fp.get("webgl") or {}
        w2 = fp.get("webgl2") or {}
        if w1.get("renderer") == renderer and w2.get("renderer") == renderer and _webgl_params(w1):
            best_with_wgl = fp
            gpu_info = fp.get("gpuInfo") or {}
            adapter_info = ((gpu_info.get("adapter") or {}).get("default") or {}).get("info") or {}
            if gpu_info.get("unmaskedRenderer") == renderer and adapter_info.get("vendor"):
                return fp
    return best_with_wgl or best


def generate_chrome_camou_config(
    os_profile: str = "win11",
    width: int = 1920,
    height: int = 1080,
    chrome_version: str = _CHROME_FULL_VERSION,
) -> Dict[str, Any]:
    """Generate a coherent CAMOU_CONFIG dict for MotoX Chrome from fpgen."""
    prof = (os_profile or "win11").lower()
    milestone = int(str(chrome_version).split(".", 1)[0])

    if prof in ("windows", "win10", "win11"):
        os_key = "win"
        fpgen_os = "Windows"
        renderer_re = r"Direct3D11|D3D11"
        plat_ver = "10.0.0" if prof == "win10" else "15.0.0"
        arch = "x86"
        ua = f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{milestone}.0.0.0 Safari/537.36"
        nav_plat = "Win32"
        ch_plat = "Windows"
        taskbar = 40
    elif prof in ("mac_arm", "mac_intel", "macos", "mac"):
        os_key = "mac"
        fpgen_os = "macOS"
        renderer_re = r"Metal" if prof == "mac_arm" else r"OpenGL 4\.1|Metal"
        plat_ver = "15.3.1" if prof == "mac_arm" else "13.6.0"
        arch = "arm" if prof == "mac_arm" else "x86"
        ua = f"Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{milestone}.0.0.0 Safari/537.36"
        nav_plat = "MacIntel"
        ch_plat = "macOS"
        taskbar = 25
    else:
        os_key = "lin"
        fpgen_os = "Linux"
        renderer_re = r"OpenGL|Mesa|Vulkan"
        plat_ver = "6.12.0"
        arch = "x86"
        ua = f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{milestone}.0.0.0 Safari/537.36"
        nav_plat = "Linux x86_64"
        ch_plat = "Linux"
        taskbar = 27

    cfg: Dict[str, Any] = {
        "navigator.userAgent": ua,
        "navigator.platform": nav_plat,
        "navigator.maxTouchPoints": 0,
        "userAgentData.brand": "Google Chrome",
        "userAgentData.platform": ch_plat,
        "userAgentData.platformVersion": plat_ver,
        "userAgentData.architecture": arch,
        "userAgentData.bitness": "64",
        "userAgentData.model": "",
        "userAgentData.uaFullVersion": chrome_version,
        "userAgentData.mobile": False,
        "userAgentData.wow64": False,
        "screen.width": int(width),
        "screen.height": int(height),
        "screen.availWidth": int(width),
        "screen.availHeight": max(200, int(height) - taskbar),
        "screen.availLeft": 0,
        "screen.availTop": taskbar if os_key == "mac" else 0,
        "screen.colorDepth": 24,
        "screen.pixelDepth": 24,
        "window.devicePixelRatio": 1,
        "AudioContext:sampleRate": 48000,
        "AudioContext:maxChannelCount": 2,
    }

    try:
        fp = _draw_coherent_fp(fpgen_os, renderer_re)
    except Exception:
        fp = None

    if fp:
        gpu = fp.get("gpu") or {}
        if gpu.get("vendor") and gpu.get("renderer"):
            cfg["webGl:vendor"] = gpu["vendor"]
            cfg["webGl:renderer"] = gpu["renderer"]
        w1, w2 = fp.get("webgl") or {}, fp.get("webgl2") or {}
        if w1.get("renderer") == gpu.get("renderer") and w2.get("renderer") == gpu.get("renderer"):
            p1, p2 = _webgl_params(w1), _webgl_params(w2)
            if p1:
                cfg["webGl:parameters"] = p1
            if p2:
                cfg["webGl2:parameters"] = p2
            if isinstance(w1.get("supportedExtensions"), list):
                cfg["webGl:supportedExtensions"] = w1["supportedExtensions"]
            if isinstance(w2.get("supportedExtensions"), list):
                cfg["webGl2:supportedExtensions"] = w2["supportedExtensions"]

        cfg.update(_pack_webgpu(fp.get("gpuInfo"), cfg.get("webGl:renderer"), os_key))
        cfg.update(_pack_codecs(fp, os_key))

        devices = fp.get("devices")
        if isinstance(devices, dict):
            listed = [f"{k}|||" for k in ("audioinput", "videoinput", "audiooutput") if (devices.get(k) or 0) > 0]
            if listed:
                cfg["mediaDevices:enumerated"] = listed

        voices = _pack_voices(fp.get("voices"), include_network=True)
        if voices:
            cfg["voices"] = voices

        all_fonts = fp.get("allFonts")
        if os_key == "win":
            # Only claim Windows fonts actually installed in /usr/local/share/fonts/windows
            cfg["fonts"] = list(_ESSENTIAL_FONTS["win"])
        elif isinstance(all_fonts, list) and all_fonts:
            seen = {}
            for name in [*all_fonts, *_ESSENTIAL_FONTS[os_key]]:
                if isinstance(name, str):
                    seen.setdefault(name.lower(), name)
            cfg["fonts"] = list(seen.values())

    # Ensure sensible defaults if fpgen missed any critical field
    if "webGl:renderer" not in cfg:
        if os_key == "win":
            cfg["webGl:vendor"] = "Google Inc. (NVIDIA)"
            cfg["webGl:renderer"] = "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x00002504) Direct3D11 vs_5_0 ps_5_0, D3D11)"
        elif os_key == "mac":
            cfg["webGl:vendor"] = "Google Inc. (Apple)"
            cfg["webGl:renderer"] = "ANGLE (Apple, ANGLE Metal Renderer: Apple M2, Unspecified Version)"
    if "voices" not in cfg:
        if os_key == "win":
            cfg["voices"] = list(_WIN_DEFAULT_VOICES)
        elif os_key == "mac":
            cfg["voices"] = list(_MAC_DEFAULT_VOICES)
    if "mediaDevices:enumerated" not in cfg:
        cfg["mediaDevices:enumerated"] = ["audioinput|||", "videoinput|||", "audiooutput|||"]
    if "fonts" not in cfg:
        cfg["fonts"] = list(_ESSENTIAL_FONTS[os_key])

    return cfg

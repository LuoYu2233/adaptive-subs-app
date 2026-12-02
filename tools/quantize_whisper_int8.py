"""Re-quantize a CTranslate2 Whisper model directory (e.g. fp16 from Hugging Face) to int8 on disk.

Uses only ctranslate2 + numpy (no torch/transformers needed). Cuts faster-distil-whisper-small.en
from ~335 MB to ~169 MB and speeds up CPU load time ~3x while matching runtime compute_type="int8".

Usage:
    .venv/Scripts/python tools/quantize_whisper_int8.py app/models/faster-distil-whisper-small.en
"""
from __future__ import annotations

import re
import shutil
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np
import ctranslate2.specs.model_spec as ms
from ctranslate2.specs.whisper_spec import WhisperSpec

ID_TO_DTYPE = {
    ms._dtype_to_type_id(d): d
    for d in ("float32", "int8", "int16", "int32", "float16", "bfloat16")
}
DTYPE_TO_NP = {
    "float32": np.float32,
    "int8": np.int8,
    "int16": np.int16,
    "int32": np.int32,
    "float16": np.float16,
}


def read_model_bin(path: Path):
    variables: dict[str, np.ndarray | np.generic] = {}
    aliases: list[tuple[str, str]] = []
    with open(path, "rb") as f:
        def rstr() -> str:
            n = struct.unpack("H", f.read(2))[0]
            return f.read(n)[:-1].decode("utf-8")

        ver = struct.unpack("I", f.read(4))[0]
        spec_name = rstr()
        rev = struct.unpack("I", f.read(4))[0]
        nvar = struct.unpack("I", f.read(4))[0]
        for _ in range(nvar):
            name = rstr()
            rank = struct.unpack("B", f.read(1))[0]
            dims = struct.unpack("I" * rank, f.read(4 * rank))
            tid = struct.unpack("B", f.read(1))[0]
            nb = struct.unpack("I", f.read(4))[0]
            raw = f.read(nb)
            dt = ID_TO_DTYPE[tid]
            arr = np.frombuffer(raw, dtype=DTYPE_TO_NP[dt]).copy()
            variables[name] = arr.reshape(dims) if dims else arr[0]
        nalias = struct.unpack("I", f.read(4))[0]
        for _ in range(nalias):
            aliases.append((rstr(), rstr()))
        if f.read(1):
            raise ValueError(f"Unexpected trailing bytes in {path}")
    return ver, spec_name, rev, variables, aliases


def _set_attr_path(root, path: str, val):
    parts = path.split("/")
    obj = root
    for p in parts[:-1]:
        if hasattr(obj, p):
            obj = getattr(obj, p)
        else:
            m = re.fullmatch(r"(.+)_(\d+)", p)
            if not m:
                raise AttributeError(f"Cannot resolve {p!r} on {type(obj).__name__}")
            obj = getattr(obj, m.group(1))[int(m.group(2))]
    setattr(obj, parts[-1], val)


def is_already_int8(model_bin: Path) -> bool:
    _, spec_name, _, variables, _ = read_model_bin(model_bin)
    if spec_name != "WhisperSpec":
        raise ValueError(f"Expected WhisperSpec, got {spec_name}")
    return any(k.endswith("_scale") for k in variables)


def quantize_dir(model_dir: Path, quantization: str = "int8") -> tuple[float, float]:
    """Quantize model_dir/model.bin in-place (atomically via temp file). Returns (before_mb, after_mb)."""
    model_bin = model_dir / "model.bin"
    if not model_bin.exists():
        raise FileNotFoundError(f"Missing {model_bin}")
    before_mb = model_bin.stat().st_size / 1e6
    ver, spec_name, rev, variables, aliases = read_model_bin(model_bin)
    if spec_name != "WhisperSpec":
        raise ValueError(f"Expected WhisperSpec, got {spec_name}")
    if any(k.endswith("_scale") for k in variables):
        return before_mb, before_mb

    enc_layers = max(int(m.group(1)) for k in variables if (m := re.match(r"encoder/layer_(\d+)/", k))) + 1
    dec_layers = max(int(m.group(1)) for k in variables if (m := re.match(r"decoder/layer_(\d+)/", k))) + 1
    enc_heads = int(variables["encoder/num_heads"])
    dec_heads = int(variables["decoder/num_heads"])

    spec = WhisperSpec(enc_layers, enc_heads, dec_layers, dec_heads)
    for name, arr in variables.items():
        _set_attr_path(spec, name, ms.NumpyVariable(np.asarray(arr)))
    for alias, target in aliases:
        _set_attr_path(spec, alias, ms.NumpyVariable(np.asarray(variables[target])))

    spec.optimize(quantization=quantization)

    with tempfile.NamedTemporaryFile(dir=model_dir, prefix="model.int8.", suffix=".tmp", delete=False) as tf:
        tmp_path = Path(tf.name)
    try:
        spec._serialize(str(tmp_path))
        # Quick load verification before replacing the original file
        import ctranslate2
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            for f in model_dir.iterdir():
                if f.is_file() and f.name != "model.bin" and f != tmp_path:
                    shutil.copy2(f, td_path / f.name)
            shutil.copy2(tmp_path, td_path / "model.bin")
            ctranslate2.models.Whisper(str(td_path), device="cpu", compute_type="int8", intra_threads=2)
        tmp_path.replace(model_bin)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    # Remove huggingface_hub .cache metadata if present (avoid bloating PyInstaller bundle)
    cache_dir = model_dir / ".cache"
    if cache_dir.is_dir():
        shutil.rmtree(cache_dir, ignore_errors=True)

    after_mb = model_bin.stat().st_size / 1e6
    return before_mb, after_mb


def main():
    if len(sys.argv) < 2:
        sys.exit("Usage: quantize_whisper_int8.py <model_dir> [int8|int8_float32]")
    model_dir = Path(sys.argv[1]).resolve()
    quant = sys.argv[2] if len(sys.argv) > 2 else "int8"
    before, after = quantize_dir(model_dir, quant)
    if before == after:
        print(f"Already quantized: {model_dir / 'model.bin'} ({after:.2f} MB)")
    else:
        print(f"Quantized ({quant}): {before:.2f} MB -> {after:.2f} MB (saved {before - after:.2f} MB)")


if __name__ == "__main__":
    main()

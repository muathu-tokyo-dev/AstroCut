"""Build the shader bytecode for a frozen Windows application without opening a device."""
from pathlib import Path
import sys

from editor import gpu_composite, gpu_d3d11, gpu_export, gpu_optical, gpu_scopes, gpu_waveform


def build(directory):
    directory.mkdir()
    for name, function in (
        ("export_nv12", gpu_export.nv12_code),
        ("export_p010", lambda: gpu_export.nv12_code(10)),
        ("preview", gpu_d3d11.shader_code),
        ("composite", gpu_composite.mix_code),
        ("optical", gpu_optical.optical_code),
        ("scopes", gpu_scopes._code),
        ("waveform", lambda: gpu_d3d11.compile_cs(gpu_waveform.WAVE_CS)),
    ):
        code = function()
        if not code.startswith(b"DXBC"):
            raise ValueError(f"Missing bytecode for {name}")
        (directory / (name + ".cso")).write_bytes(code)


if __name__ == "__main__":
    build(Path(sys.argv[1]))

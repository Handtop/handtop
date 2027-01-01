"""Check the final depmod index and symbol versions without loading any code."""
import hashlib
from pathlib import Path
import struct
import subprocess
import sys


# H700 20261001, both RAM types. Recheck the two offsets on a kernel change.
KERNEL_SHA256 = "a349c7239839093f47dd75ebcde7a20796b84aed742e13b9c400fed7edbfadb3"
KSYMTAB, KCRCTAB = 0x17FDCA8, 0x18281AC
NEEDS = {
    "btusb": {"btintel", "btbcm", "btmtk", "btrtl", "bluetooth"},
    "btrtl": {"bluetooth"},
    "rfcomm": {"bluetooth"},
    "snd_soc_sunxi_ahub": {"snd_soc_sunxi_ahub_dam"},
    "sunxi-cedrus": {"v4l2-vp9"},
}


def kernel_versions(image):
    # KERNEL is a raw arm64 Image. The second word of each 12-byte kernel_symbol
    # points to its name relative to that word. The following CRCs have the same
    # sort order (Linux 7.2 include/asm-generic/vmlinux.lds.h, RO_DATA).
    if hashlib.sha256(image).hexdigest() != KERNEL_SHA256:
        raise SystemExit("unknown H700 KERNEL: check the export table offsets in check-modules.py")
    exports = {}
    for index, entry in enumerate(range(KSYMTAB, KCRCTAB, 12)):
        pos = entry + 4
        start = pos + struct.unpack_from("<i", image, pos)[0]
        name = image[start:image.index(b"\0", start)].decode("ascii")
        exports[name] = struct.unpack_from("<I", image, KCRCTAB + 4 * index)[0]
    return exports


def versions(root, path, option):
    # The Update suite can use the candidate's kmod without an extra host dependency.
    text = subprocess.check_output(["chroot", str(root), "/sbin/modprobe", option, str(path)],
                                   text=True, timeout=30)
    if not text.strip():
        raise SystemExit(f"{path}: no symbols from {option}")
    return {name: int(crc, 16) for crc, name in (line.split() for line in text.splitlines())}


def check_modules(root, kver, kernel, modules):
    directory = Path("usr/lib/modules") / kver
    # Each modules.dep row lists the full load chain. Only providers on that
    # row can supply the imports, even when another .ko exports the right name.
    deps = {}
    for line in (root / directory / "modules.dep").read_text().splitlines():
        path, chain = line.split(":", 1)
        deps[path] = chain.split()
    exports = {}
    pending = set(modules)
    checked = set()
    while pending:
        path = pending.pop()
        if path not in deps or not (root / directory / path).is_file():
            raise SystemExit(f"module missing from root or modules.dep: {path}")
        checked.add(path)
        missing = NEEDS.get(Path(path).stem, set()) - {Path(p).stem for p in deps[path]}
        if missing:
            raise SystemExit(f"{path}: missing dependencies {sorted(missing)}")
        providers = kernel.copy()
        for provider in deps[path]:
            if provider not in exports:
                exports[provider] = versions(root, Path("/") / directory / provider, "--show-exports")
            providers.update(exports[provider])
            if provider not in checked:
                pending.add(provider)
        for name, crc in versions(root, Path("/") / directory / path, "--show-modversions").items():
            if providers.get(name) != crc:
                raise SystemExit(f"{path}: no matching provider for {name} (needs {crc:#010x})")


if __name__ == "__main__":
    root, kver, image = sys.argv[1:]
    lines = Path(__file__).with_name("modules.txt").read_text().splitlines()
    check_modules(Path(root), kver, kernel_versions(Path(image).read_bytes()),
                  [name for line in lines if (name := line.partition("#")[0].strip())])

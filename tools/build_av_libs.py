# donacord - Copyright (C) 2025-2026 SparkLost. All Rights Reserved.
# Source-available under the Donacord License. See LICENSE for terms.
# Redistribution of modified versions is not permitted.

import ctypes
import glob
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import urllib.request

DEBUG = False

X265_VER = "4.3"
X265_BUILD = 217   # get this in ./.venv/lib/python3.15/site-packages/av.libs/ as a suffix of libavcodec.so
XORGPROTO_VER = "2024.1"
XAU_VER = "1.0.12"
XCB_PROTO_VER = "1.17.0"
XCB_VER = "1.17.0"
X265_URL = f"https://github.com/Multicorewareinc/x265/releases/download/{X265_VER}/x265_{X265_VER}.tar.gz"
XORG_URL = "https://xorg.freedesktop.org/archive/individual/{group}/{name}-{ver}.tar.gz"
XCB_LIBS = ("libxcb.so", "libxcb-shape.so", "libxcb-shm.so", "libxcb-xfixes.so")
CMAKE_ARGS = [
    "-DCMAKE_BUILD_TYPE=MinSizeRel",
    "-DCMAKE_POLICY_VERSION_MINIMUM=3.5",
    "-DCMAKE_POLICY_DEFAULT_CMP0069=NEW",
    "-DCMAKE_INTERPROCEDURAL_OPTIMIZATION=ON",
]
X265_ARGS = [
    "-DGIT_ARCHETYPE=1",
    "-DENABLE_CLI=OFF",
    "-DENABLE_LIBNUMA=OFF",
    "-DENABLE_ASSEMBLY=ON",
    "-DENABLE_SHARED=ON",
]


def get_env():
    """Environment for build commands, without foreign flag variables on windows"""
    env = os.environ.copy()
    for name in ("CFLAGS", "CXXFLAGS"):
        env[name] = env.get(name, "").replace("-fvisibility=hidden", "")
    if os.path.basename(env.get("LD", "")) == "lld":
        env["LD"] = "ld.lld"
    if sys.platform == "win32":
        for name in ("CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS"):
            env.pop(name, None)
    return env


def run(cmd, cwd, env=None, silent=False):
    """Run command and show its output on failure"""
    env = get_env() if env is None else env
    result = subprocess.run(cmd, cwd=cwd, env=env, capture_output=not DEBUG, text=True, check=False)
    if result.returncode != 0 and not silent:
        print(result.stdout)
        print(result.stderr)
        raise subprocess.CalledProcessError(result.returncode, cmd)


def download_source(url, dest):
    """Download and extract tarball"""
    os.makedirs(dest, exist_ok=True)
    archive = os.path.join(dest, "source.tar")
    urllib.request.urlretrieve(url, archive)
    with tarfile.open(archive) as tar:
        top_dir = tar.getnames()[0].split("/")[0]
        tar.extractall(dest, filter="data")
    os.remove(archive)
    return os.path.join(dest, top_dir)


def build_x265(build_dir):
    """Build x265, return path to the library"""
    tools = ["cmake", "make"]
    if platform.machine() == "x86_64":
        tools.append("nasm")
    missing = [tool for tool in tools if not shutil.which(tool)]
    if missing:
        raise RuntimeError(f"Missing build tools: {", ".join(missing)}")
    work_dir = os.path.abspath(os.path.join(build_dir, "x265"))
    build = os.path.join(work_dir, "build")
    output = os.path.join(work_dir, "libx265.so")
    print("  Downloading and building x265 library")
    source = download_source(X265_URL, os.path.join(work_dir, "source"))
    source = os.path.join(source, "source")
    run(["cmake", "-S", source, "-B", build, *CMAKE_ARGS, *X265_ARGS], cwd=os.getcwd())
    run(["cmake", "--build", build, "--parallel"], cwd=os.getcwd())
    library = os.path.join(build, "libx265.so")
    api_get = getattr(ctypes.CDLL(library), f"x265_api_get_{X265_BUILD}")
    api_get.restype = ctypes.c_void_p
    shutil.copyfile(library, output)
    return output


def build_libxcb(build_dir):
    """Build libxcb and its extensions, return paths to the libraries"""
    tools = ("make", "pkg-config")
    missing = [tool for tool in tools if not shutil.which(tool)]
    if missing:
        raise RuntimeError(f"Missing build tools: {", ".join(missing)}")
    work_dir = os.path.abspath(os.path.join(build_dir, "libxcb"))
    outputs = [os.path.join(work_dir, name) for name in XCB_LIBS]
    if all(os.path.exists(output) for output in outputs):
        return outputs
    prefix = os.path.join(work_dir, "prefix")

    # special env setup
    env = get_env()
    env["CFLAGS"] = f"{env["CFLAGS"]} -Os"
    env["PYTHON"] = sys.executable
    env["PKG_CONFIG_LIBDIR"] = os.pathsep.join(os.path.join(prefix, folder, "pkgconfig") for folder in ("lib", "share"))

    # must be in this order
    for group, name, ver, args in (
        ("proto", "xorgproto", XORGPROTO_VER, []),
        ("lib", "libXau", XAU_VER, ["--disable-shared", "--enable-static", "--with-pic"]),
        ("proto", "xcb-proto", XCB_PROTO_VER, []),
        ("lib", "libxcb", XCB_VER, ["--disable-static", "--without-doxygen", "--disable-devel-docs"]),
    ):
        print(f"  Downloading and building {name} library")
        source = download_source(XORG_URL.format(group=group, name=name, ver=ver), os.path.join(work_dir, name))
        run(["./configure", f"--prefix={prefix}", f"--libdir={os.path.join(prefix, "lib")}", *args], cwd=source, env=env)
        run(["make", f"-j{os.cpu_count()}"], cwd=source, env=env)
        run(["make", "install"], cwd=source, env=env)

    for name, output in zip(XCB_LIBS, outputs):
        shutil.copyfile(os.path.join(prefix, "lib", name), output)
    return outputs


def replace_av_libs(libs_dir, lib_paths):
    """Replace bundled libraries, keeping their hashed names"""
    to_rename = {}
    pairs = []
    mismatch = []
    for lib_path in lib_paths:
        so_name = subprocess.check_output(["patchelf", "--print-soname", lib_path], text=True).strip()
        file_name = os.path.basename(lib_path).removesuffix(".so")
        for target in glob.glob(os.path.join(libs_dir, f"{file_name}-{"[0-9a-f]" * 8}.so*")):
            target_name = os.path.basename(target)
            if target_name.split(".so")[1].startswith(so_name.split(".so")[1]):
                to_rename[so_name] = target_name
                pairs.append((lib_path, target))
            else:
                mismatch.append(target_name)
    needed_args = []
    for old, new in to_rename.items():
        needed_args += ["--replace-needed", old, new]
    for lib_path, target in pairs:
        os.remove(target)
        shutil.copy2(lib_path, target)
        subprocess.run(["patchelf", "--set-soname", os.path.basename(target), "--set-rpath", "$ORIGIN", *needed_args, target], check=True)
    return mismatch

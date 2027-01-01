#!/usr/bin/env python3
"""Build the Seats app from Matrix and Ny, and optionally run it in a new iOS Simulator."""
import argparse
import json
from pathlib import Path
import platform
import plistlib
import shutil
import struct
import subprocess
import time
import uuid

HERE = Path(__file__).resolve().parent
RUNTIME = HERE.parents[1] / "nilruntime-freestanding/freestanding_runtime.cpp"
BUNDLE = "com.execsoftware.nil.seats"
RESULT = 14 * 12 - 7
DEVICE = "ios/arm64"
SIMULATORS = ("ios-simulator/arm64", "ios-simulator/x86_64")


def run(*args, timeout=90):
    return subprocess.check_output(args, text=True, timeout=timeout).strip()


def inspect_macho(path, target, kind):
    data = path.read_bytes()
    magic, cpu, _, actual_kind, count, length = struct.unpack_from("<6I", data)
    machine = 0x0100000C if target.endswith("/arm64") else 0x01000007
    if (magic, cpu, actual_kind) != (0xFEEDFACF, machine, kind):
        raise ValueError(f"{path} is not the expected {target} Mach-O file")
    offset, platforms = 32, []
    for _ in range(count):
        command, size = struct.unpack_from("<II", data, offset)
        if size < 8 or offset + size > 32 + length:
            raise ValueError(f"{path} has an invalid Mach-O command")
        if command == 0x32:  # LC_BUILD_VERSION
            platforms.append(struct.unpack_from("<I", data, offset + 8)[0])
        offset += size
    if offset != 32 + length or platforms != [2 if target == DEVICE else 7]:
        raise ValueError(f"{path} has unexpected platform commands {platforms}")


def compile_program(args, folder, target):
    common = [args.compiler, "--quiet", "--no-stdlib", "-I", HERE,
              "--cfg-target=" + target, HERE / "main.matrix"]
    bytecode = folder / "seats.nil"
    run(*common, "--no-bundle", "-o", bytecode)
    vm = subprocess.run([args.compiler.with_name("nilinterpreter"), "--no-ai",
                         "--strict-bounds", bytecode], timeout=30)
    if vm.returncode != RESULT:
        raise ValueError(f"{target} VM returned {vm.returncode}, expected {RESULT}")
    original, renamed = folder / "program.o", folder / "seats.o"
    run(*common, "--emit-object", "--unmanaged", "--no-context-registration", "-o", original)
    run(args.llvm_bin / "llvm-objcopy", "--redefine-sym", "_main=_nil_mobile_main",
        original, renamed)
    inspect_macho(renamed, target, 1)  # MH_OBJECT
    # Reject dependencies outside the real scalar runtime before the Apple link.
    symbols = run(args.llvm_bin / "llvm-nm", "-g", "-P", renamed)
    actual = sorted(tuple(line.split()[:2]) for line in symbols.splitlines())
    hooks = ("abi_version", "context_begin", "context_end", "fail", "profile_site")
    expected = [("_nil_mobile_main", "T")] + [("_nyrt_" + name, "U") for name in hooks]
    if actual != sorted(expected):
        raise ValueError(f"{target} entry or runtime contract changed: {actual}")
    print(f"{target} VM returned {RESULT}, Mach-O entry and imports verified", flush=True)
    return renamed


def link_app(folder, target, triple, program):
    device = target == DEVICE
    sdk = "iphoneos" if device else "iphonesimulator"
    app = folder / "Seats.app"
    app.mkdir()
    info = {
        "CFBundleIdentifier": BUNDLE, "CFBundleExecutable": "Seats",
        "CFBundleName": "Seats", "CFBundlePackageType": "APPL",
        "CFBundleVersion": "1", "CFBundleShortVersionString": "1.0",
        "CFBundleInfoDictionaryVersion": "6.0", "CFBundleDevelopmentRegion": "en",
        "CFBundleSupportedPlatforms": ["iPhoneOS" if device else "iPhoneSimulator"],
        "MinimumOSVersion": "15.0", "UIDeviceFamily": [1], "LSRequiresIPhoneOS": True,
        "UILaunchScreen": {},
        "UIApplicationSceneManifest": {
            "UIApplicationSupportsMultipleScenes": False,
            "UISceneConfigurations": {"UIWindowSceneSessionRoleApplication": [
                {"UISceneConfigurationName": "Seats", "UISceneDelegateClassName": "SeatScene"}
            ]},
        },
    }
    (app / "Info.plist").write_bytes(plistlib.dumps(info))
    sysroot = run("xcrun", "--sdk", sdk, "--show-sdk-path")
    compiler = ["xcrun", "--sdk", sdk, "clang++", "-target", triple, "-isysroot", sysroot,
                "-std=c++17", "-O2", "-fPIC"]
    runtime = folder / "runtime.o"
    # Compile the portable source for this specific Apple SDK. The SDK's
    # prebuilt freestanding archive belongs to its development host.
    run(*compiler, "-fno-exceptions", "-fno-rtti", "-c", RUNTIME, "-o", runtime)
    inspect_macho(runtime, target, 1)
    run(*compiler, "-fobjc-arc", HERE / "Seats.mm", program, runtime,
        "-framework", "UIKit", "-framework", "Foundation", "-o", app / "Seats")
    inspect_macho(app / "Seats", target, 2)  # MH_EXECUTE
    if not device:
        run("codesign", "--force", "--sign", "-", "--timestamp=none", app)
        run("codesign", "--verify", "--strict", app)
    print(f"Linked {target} at {app}", flush=True)
    return app


def simctl(*args, timeout=90):
    return run("xcrun", "simctl", *args, timeout=timeout)


def simulator_pair():
    inventory = json.loads(simctl("list", "--json"))
    choices = []
    for runtime in inventory["runtimes"]:
        ident = runtime["identifier"]
        if not runtime.get("isAvailable") or ".SimRuntime.iOS-" not in ident:
            continue
        version = tuple(map(int, runtime["version"].split(".")))
        if version < (15,):
            continue
        # Prefer an iPhone type known to be paired with this installed runtime.
        # Only use its type identifier. Never boot or modify an existing device.
        for item in inventory["devices"].get(ident, []):
            model = item.get("deviceTypeIdentifier", "")
            if item.get("isAvailable") and ".SimDeviceType.iPhone-" in model:
                choices.append((version, 1, model, ident))
        for item in runtime.get("supportedDeviceTypes", []):
            if ".SimDeviceType.iPhone-" in item["identifier"]:
                choices.append((version, 0, item["identifier"], ident))
    if not choices:
        raise RuntimeError("No installed iOS 15 or newer simulator with a compatible iPhone type")
    return max(choices)[2:]


def launch(app):
    model, runtime = simulator_pair()
    device = str(uuid.UUID(simctl("create", "NIL-Seats-" + uuid.uuid4().hex, model, runtime)))
    print(f"Booting disposable {model} on {runtime}", flush=True)
    try:
        simctl("bootstatus", device, "-b", timeout=300)
        simctl("install", device, app)
        container = Path(simctl("get_app_container", device, BUNDLE, "data"))
        marker = container / "Documents/seat-count.txt"
        if not container.is_absolute() or not container.is_dir() or marker.exists():
            raise RuntimeError("Expected a fresh simulator data container")
        simctl("launch", device, BUNDLE)
        deadline = time.monotonic() + 60
        while not marker.is_file():
            if time.monotonic() >= deadline:
                raise RuntimeError("The simulator never presented a result")
            time.sleep(0.25)
        actual = marker.read_text(encoding="utf-8")
        if actual != str(RESULT):
            raise ValueError(f"UIKit displayed {actual!r}, expected {RESULT}")
        print(f"Simulator confirmed {actual} seats available", flush=True)
    finally:
        try:
            subprocess.run(["xcrun", "simctl", "shutdown", device], timeout=60)
        finally:
            simctl("delete", device)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, default=shutil.which("nilcompiler"))
    parser.add_argument("--llvm-bin", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New directory for artifacts")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--objects-only", action="store_true", help="Check all three slices without Xcode")
    modes.add_argument("--launch", action="store_true", help="Install and verify on a disposable simulator")
    args = parser.parse_args()
    if not args.compiler:
        parser.error("Supply --compiler or put the NIL SDK on PATH")
    args.compiler = Path(args.compiler).resolve(strict=True)
    args.llvm_bin = args.llvm_bin.resolve(strict=True)
    if not args.objects_only and platform.system() != "Darwin":
        parser.error("Use --objects-only outside macOS")
    profiles = json.loads(run(args.compiler, "--list-targets"))
    triples = {row["name"]: row["triple"] for row in profiles["targets"] if row["object"]}
    simulator = "ios-simulator/" + platform.machine()
    targets = [DEVICE, *SIMULATORS] if args.objects_only else [DEVICE, simulator]
    if not set(targets) <= triples.keys():
        parser.error(f"This compiler lacks the required LLVM backends for {targets}")
    args.output.mkdir(parents=True, exist_ok=False)
    for target in targets:
        folder = args.output.resolve() / target.replace("/", "-")
        folder.mkdir()
        program = compile_program(args, folder, target)
        if not args.objects_only:
            app = link_app(folder, target, triples[target], program)
            if args.launch and target == simulator:
                launch(app)


if __name__ == "__main__":
    main()

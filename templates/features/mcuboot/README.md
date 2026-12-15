## MCUboot · FRDM-MCXN947 Core 0

This example uses the J-Link probe, the official imgtool 2.5.0 and the full Arm GNU toolchain.
Keep a secure offline backup of your original private key. The generated development key in
`.fly-dev-keys/` is unencrypted and for testing only. Never ship or publish it. If you supplied
your own private key, set `FLY_MCUBOOT_SIGNING_KEY` to its absolute path again for signing.
The Bootloader trusts `mcuboot/public.pem`. A new key cannot restore the old trust relationship.

**Back up board data before switching from a plain APP.** This layout reserves
`[0x0, 0x40000)` for BOOT and the primary slot and `[0x100000, 0x132000)` for updates.
Move any settings or calibration data out of these regions before installation.
Use the full `default` package for the switch. If the installed plain FLY application left
data in the primary status sector, the project and offline launchers clear and verify only
that 8 KiB sector `[0x3e000, 0x40000)` before loading BOOT and APP. They skip a blank sector.

To go back, confirm the trial or finish rollback first. Once confirmed, run `make-img` and
`flash-run` from the plain project. Its native reset vector identifies the new application
even if an old image header remains. Use the full package to switch back to MCUboot.
You can still read and export supported historical archives. The current SDK and its offline
launchers refuse to flash a legacy signed APP-only release without an offset-v1 BOOT binding,
even on a blank board or a board running a plain APP. Use the original SDK and matching BOOT
for that release, or rebuild with the current template.

From the project directory, run (on Windows use `build.bat` instead of `./build.sh`):

```sh
./build.sh make-img
./build.sh flash-run
./build.sh log
```

`./build.sh log` reads APP RTT. Look for `[APP] MCUboot version 1.0.0+0 state=confirmed`.
If you missed the startup message, press Ctrl+C and run `python3 mcuboot.py status`.
Stop each reader before starting another reader, flashing or upgrading.

To see BOOT startup, swap, rollback or rejection messages, extract the matching **default**
J-Link ZIP under `image/exports/jlink/default/`. In the extracted directory, run
`./log.sh --partition BOOT` or `./log.sh --partition APP` (Windows: `log.bat --partition BOOT`
or `log.bat --partition APP`). Each session appends to `log.txt`. The APP-only ZIP has no BOOT symbols.

The initial version is `1.0.0+0`. Use `FLY_MCUBOOT_VERSION=2.0.0+0 ./build.sh make-img`
to build your next release (Windows CMD: `set FLY_MCUBOOT_VERSION=2.0.0+0` then `build.bat make-img`).
The version stays selected in this build directory until changed or cleaned.

The `default` package contains BOOT and APP. For a confirmed board with the same BOOT
binary, use `./build.sh make-img app-only` then `./build.sh flash-run app-only` to replace only APP.
To build the executables separately after configuration use
`cmake --build build/cmake --target fly_boot` or `cmake --build build/cmake --target fly_app`.
The OTA payload is the unmodified `APP.signed.bin` from the archive. Keep the corresponding ELF and
`.debug` files for debugging. To re-export a J-Link ZIP without a private key, use
`./build.sh make-img --via jlink --artifact <path-to-manifest.json>`. Replace the placeholder
with the path to the original archive's `manifest.json`. Keep its files together. The export
uses imgtool 2.5.0 and the archived public key to verify the signed image.

**Old standalone J-Link ZIPs do not gain update-state checks when the SDK is upgraded.**
Before using an older package on an MCUboot device, re-export it from the original archive
with the current SDK, even for a plain APP.

### Test confirmation and rollback

Use the Python interpreter for your platform (`py` on Windows). Install the SEGGER J-Link
package first. Select a probe with `python3 mcuboot.py --serial <SN> status` if needed.
When automatic detection fails, point `JLINK_LIBRARY` to the absolute library path.

```sh
python3 mcuboot.py status
FLY_MCUBOOT_VERSION=2.0.0+0 ./build.sh make-img
python3 mcuboot.py upgrade
python3 mcuboot.py confirm
python3 mcuboot.py reset
FLY_MCUBOOT_VERSION=3.0.0+0 ./build.sh make-img
python3 mcuboot.py upgrade
python3 mcuboot.py reset
python3 mcuboot.py status
```

Expect confirmed V1, trial V2, confirmed V2 after reset, trial V3 and then confirmed V2 again.
Use `upgrade` for this exercise. Direct programming replaces the running application and skips
the trial. While a trial is active, confirm after self-test or reset to revert before another
upgrade or direct write. To stage the same image separately, use
`python3 mcuboot.py download build/cmake/app.signed.bin` then `python3 mcuboot.py request-test`.

The timer in `app/biz/update.c` polls the example download channel. Replace it with your
transport using the public interface in `package/mcuboot/mcxn947/fly_update.h` in the SDK.
Receive the entire signed file, call begin with its size and SHA-256, write consecutive chunks,
finish verification, request a test boot and reset. Confirm only after your business self-test.

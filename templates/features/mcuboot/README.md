## MCUboot example

This example uses the J-Link probe, the official imgtool 2.5.0 and the full Arm GNU toolchain.
Keep a secure offline backup of your original private key. The generated development key in
`.fly-dev-keys/` is unencrypted and for testing only. Never ship or publish it. If you supplied
your own private key, set `FLY_MCUBOOT_SIGNING_KEY` to its absolute path again for signing.
The Bootloader trusts `mcuboot/public.pem`. A new key cannot restore the old trust relationship.

**Back up board data before switching from a plain APP.** On FRDM-MCXN947 Core 0, this layout
reserves `[0x0, 0x40000)` for BOOT and the primary slot and `[0x100000, 0x132000)` for updates.
Move any settings or calibration data out of these regions and prepare erased swap status before
loading the full `default` package. J-Link writes the archived partitions to their declared addresses.
To switch back to a plain APP, package and flash it from the plain project.

You can still read and export supported historical archives. To write a signed APP-only release
with J-Link, the archive must identify its BOOT and the board must have that BOOT installed.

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

The `default` package contains BOOT and APP. For a board with the same BOOT binary, use `./build.sh make-img app-only` then `./build.sh flash-run app-only` to replace only APP.
To build the executables separately after configuration use
`cmake --build build/cmake --target fly_boot` or `cmake --build build/cmake --target fly_app`.
The OTA payload is the unmodified `APP.signed.bin` from the archive. Keep the corresponding ELF and
`.debug` files for debugging. To re-export a J-Link ZIP without a private key, use
`./build.sh make-img --via jlink --artifact <path-to-manifest.json>`. Replace the placeholder
with the path to the original archive's `manifest.json`. Keep its files together. The export
uses imgtool 2.5.0 and the archived public key to verify the signed image.

An existing standalone J-Link ZIP keeps the launchers it was exported with. Re-export the
original archive to use the current launchers.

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
the trial. Before direct programming, use `mcuboot.py status` to check the board if an update
may be running. Confirm after self-test or reset to revert before continuing. To stage the same image separately, use
`python3 mcuboot.py download build/cmake/app.signed.bin` then `python3 mcuboot.py request-test`.

The timer in `app/biz/update.c` polls the example download channel. Replace it with your
transport using the update interface in the board's MCUboot adapter. For FRDM-MCXN947 Core 0,
it is `templates/boards/frdm-mcxn947-core0/mcuboot/fly_update.h` in the SDK.
Receive the entire signed file, call begin with its size and SHA-256, write consecutive chunks,
finish verification, request a test boot and reset. Confirm only after your business self-test.

# Sign, flash and confirm an MCUboot release

## Before the first flash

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

## Check the running image

Run these commands in the project directory. On Windows use `build.bat` in place of `./build.sh`.

```sh
./build.sh make-img
./build.sh flash-run
./build.sh log
```

`./build.sh log` reads APP RTT. Look for `[APP] MCUboot version 1.0.0+0 state=confirmed`.
Close the reader before opening a different session or programming the board.

To see BOOT startup, swap, rollback or rejection messages, extract the matching **default**
J-Link ZIP under `image/exports/jlink/default/`. In the extracted directory, run
`./log.sh --partition BOOT` or `./log.sh --partition APP` (Windows: `log.bat --partition BOOT`
or `log.bat --partition APP`). Each session appends to `log.txt`. The APP-only ZIP has no BOOT symbols.

## Package the next version or export an archive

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

## Confirm a trial

`app/biz/boot_confirm.c` confirms a trial after the application event loop starts and
`board_boot_self_test()` succeeds. The default check covers the vector table and image
header. Include `board/boot.h` and define `bool board_boot_self_test(void)` to run your
own checks. Return true only when the application is ready for confirmation.
A candidate that remains unconfirmed is rolled back on the next reset.

## Receive an update over a custom transport

For a custom transport, enable `CONFIG_PACKAGE_MCUBOOT_UPDATE` and include
`board/update.h`. Call the receiver from a single application context. Use
`board_update_get_info()` for download progress and `board_boot_get_info()` for
the running version and boot state. After `board_update_request_trial()` succeeds,
the receiver is idle and the boot state is pending. Call `board_reset()` from
`board/board.h` when the application is ready to restart.

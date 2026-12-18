# Sign, flash and confirm an MCUboot release

## Before the first flash

Use the full Arm GNU toolchain and imgtool 2.5.0. In the project root, run
`./build.sh make-img` (`build.bat make-img` on Windows). Check the BOOT and APP
entries in the manifest under `image/default/Release/`.
Keep a secure offline backup of your original private key. The generated development key in
`.fly-dev-keys/` is unencrypted and for testing only. Never ship or publish it. If you supplied
your own private key, set `FLY_MCUBOOT_SIGNING_KEY` to its absolute path again for signing.
The Bootloader trusts `mcuboot/public.pem`. A new key cannot restore the old trust relationship.

FRDM-MCXN947 Core 0 defaults to a 64 KiB BOOT and two 704 KiB image slots.
The secondary area needs an extra 8 KiB swap sector. This leaves 312 KiB at the end of Flash.
Set `APP_MCUBOOT_BOOT_KIB` or `APP_MCUBOOT_SLOT_KIB` at the top of `mcuboot/project.cmake`
in multiples of 8 KiB. With only BOOT set, each slot gets 768 KiB minus BOOT.
After packaging, check the resolved byte ranges in `build/cmake/mcuboot/layout.json`.

**Back up board data before switching layouts.** The default ranges are
`[0x0, 0xC0000)` and `[0x100000, 0x1B2000)`. Move settings and calibration data out
of the selected ranges, erase swap status and install the full `default` package
with the original signing key whenever the layout changes.
To switch back to a plain APP, package and flash it from the plain project.

## Package the next version

The initial version is `1.0.0+0`. Use `FLY_MCUBOOT_VERSION=2.0.0+0 ./build.sh make-img`
to build your next release (Windows CMD: `set FLY_MCUBOOT_VERSION=2.0.0+0` then `build.bat make-img`).
The version stays selected in this build directory until changed or cleaned.

The `default` package contains BOOT and APP. Use `./build.sh make-img app-only` to package only APP for a board with the same BOOT.
To build the executables separately after configuration use
`cmake --build build/cmake --target fly_boot` or `cmake --build build/cmake --target fly_app`.
The OTA payload is the unmodified `APP.signed.bin` from the archive. Keep the corresponding ELF and
`.debug` files for debugging.

## Confirm a trial

The application confirms a trial only after `board_boot_self_test()` succeeds.
NanoSig retries on a timer after its event loop starts. The plain bare-metal
application checks after initialization and retries on interrupt wakeup.
Provide a wakeup source if your self-test needs time to complete. The default check covers the vector table and image
header. Include `board/boot.h` and define `bool board_boot_self_test(void)` to run your
own checks. Return true only when the application is ready for confirmation.
A candidate that remains unconfirmed is rolled back on the next reset.

## Receive an update over a custom transport

For a custom transport, enable `CONFIG_BOARD_UPDATE` and include
`board/update.h`. Call the receiver from a single application context. Use
`board_update_get_info()` for download progress and `board_boot_get_info()` for
the running version and boot state. After `board_update_request_trial()` succeeds,
the receiver is idle and the boot state is pending. Call `board_reset()` from
`board/board.h` when the application is ready to restart.

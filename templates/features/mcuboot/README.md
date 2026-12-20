# Sign, flash and confirm an MCUboot release

## Before the first flash

Use the full Arm GNU toolchain and imgtool 2.5.0. In the project root, run
`./build.sh make-img` (`build.bat make-img` on Windows). Check the BOOT and APP
entries in the manifest under `image/Release/`.
Keep a secure offline backup of your original private key. The generated development key in
`.fly-dev-keys/` is unencrypted and for testing only. Never ship or publish it. If you supplied
your own private key, set `FLY_MCUBOOT_SIGNING_KEY` to its absolute path again for signing.
The Bootloader trusts `boot/public.pem`. A new key cannot restore the old trust relationship.

Edit `partitions.json` in the application root. Run `./build.sh partitions` or
`build.bat partitions` before flashing. The defaults give BOOT 64 KiB, each slot
960 KiB, the swap sector 8 KiB and the unused tail 56 KiB. Set `slot` to `"auto"`
to fit both banks after allocating `boot` and `storage`. Sizes must align to 8 KiB.
Use `"storage": []` or an ordered array such as `"storage": [{"name": "params", "size": "64K"}]`.
The first entry ends at the top of Flash. Append entries to keep earlier addresses stable. Reordering entries can
move existing data even when the signed slot size stays the same.

**Back up board data before switching layouts.** The default firmware now spans
`[0x0, 0x1F2000)` including the former Core 1 reservation. Move settings and other
images out of this range first. When changing BOOT or slot size, prepare erased
swap status and install the full `default` package with the original signing key.
To switch back to a plain APP, package and flash it from the plain project.

## Customize startup

Add product startup logic in [main.c](main.c) before `board_boot_run()`. Register
extra sources in [CMakeLists.txt](CMakeLists.txt) with `target_sources(fly_boot PRIVATE ...)`.
The reset handler has initialized RAM and BOOT logging. APP clocks, peripherals
and the scheduler are not initialized. Keep `board_boot_run()` as the final call
to process upgrades, verify the image and start APP. Returning from `main()` halts BOOT.

## Package the next version

Edit `VERSION` in the respective `fly_target_partition()` calls in
[../app/CMakeLists.txt](../app/CMakeLists.txt) (signed APP, initially `1.0.0+0`)
and [CMakeLists.txt](CMakeLists.txt) (BOOT package metadata, initially `1.0.0`).
To override the signed APP version, use `FLY_APP_VERSION=2.0.0+0 ./build.sh make-img`
to build your next release (Windows CMD: `set FLY_APP_VERSION=2.0.0+0` then `build.bat make-img`).
The override stays cached. Clear the environment variable and run
`cmake -S . -B build/cmake -U FLY_APP_VERSION` to use the project version again.

The `default` package contains BOOT and APP. Use `./build.sh make-img app-only` to package only APP for a board with the same BOOT.
To build the executables separately after configuration use
`cmake --build build/cmake --target fly_boot` or `cmake --build build/cmake --target fly_app`.
The OTA payload is the unmodified `APP.signed.bin` from the archive. Keep the corresponding ELF and
`.debug` files for debugging.

## Attach a custom OTA file

If your server accepts `APP.signed.bin`, upload it directly. If it requires
a header or container, create a separate file from the signed image. Keep
`APP.signed.bin` unchanged for flashing and MCUboot verification.

In the [root CMakeLists.txt](../CMakeLists.txt), after `fly_add_mcuboot_image()`,
read the signed file path with
`get_target_property(signed_bin app_signed FLY_FIRMWARE_BIN_FILE)`.
Define a target named `ota_package` that depends on `app_signed` and runs your
converter on `"${signed_bin}"`. Set `OTA_FILE` to its absolute output path and
declare it as a byproduct. Replace the existing package declarations with

```cmake
fly_add_firmware_image(default TARGETS fly_boot app_signed
    FILES "${OTA_FILE}" DEPENDS ota_package)
fly_add_firmware_image(app-only TARGETS app_signed
    FILES "${OTA_FILE}" DEPENDS ota_package)
```

`FILES` includes the file in the firmware ZIP. `DEPENDS` builds it before packaging.
Run `./build.sh make-img app-only` (Windows `build.bat make-img app-only`) and
check the ZIP for both files. J-Link exports omit the attachment.
See the [complete CMake and Python example](https://github.com/xiaoapeng/fly/blob/master/docs/guides/application-workflow.md#附带自定义-ota-文件)
in the SDK at `docs/guides/application-workflow.md` for an optional eight-byte header.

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

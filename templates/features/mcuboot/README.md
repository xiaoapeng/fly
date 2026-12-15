## MCUboot · FRDM-MCXN947 Core 0

This example uses the J-Link probe, the official imgtool 2.5.0 and the full Arm GNU toolchain.
Keep a secure offline backup of your original private key. The generated development key in
`.fly-dev-keys/` is unencrypted and for testing only. Never ship or publish it. If you supplied
your own private key, set `FLY_MCUBOOT_SIGNING_KEY` to its absolute path again for signing.
The Bootloader trusts `mcuboot/public.pem`. A new key cannot restore the old trust relationship.

From the project directory, run (on Windows use `build.bat` instead of `./build.sh`):

```sh
./build.sh make_img
./build.sh flash-run
./build.sh log
```

Check the running version and confirmation state. Stop the log reader before using the probe.
The initial version is `1.0.0+0`. Use `FLY_MCUBOOT_VERSION=2.0.0+0 ./build.sh make_img`
to build your next release (Windows CMD: `set FLY_MCUBOOT_VERSION=2.0.0+0` then `build.bat make_img`).
The version stays selected in this build directory until changed or cleaned.

The `default` package contains BOOT and APP. For a compatible idle board with the same trusted
key, use `./build.sh make_img app-only` then `./build.sh flash-run app-only` to replace only APP.
To build the executables separately after configuration use
`cmake --build build/cmake --target fly_boot` or `cmake --build build/cmake --target fly_app`.
The OTA payload is the unmodified signed APP BIN from the archive. Keep the corresponding ELF and
.debug files for debugging. To export without a private key use
`./build.sh export --via jlink --artifact <path-to-manifest.json>`.

### Test confirmation and rollback

Use the Python interpreter for your platform (`py` on Windows). Install the SEGGER J-Link
package first. Select a probe with `python3 mcuboot.py --serial <SN> status` if needed.
When automatic detection fails, point `JLINK_LIBRARY` to the absolute library path.

```sh
python3 mcuboot.py status
FLY_MCUBOOT_VERSION=2.0.0+0 ./build.sh make_img
python3 mcuboot.py upgrade
python3 mcuboot.py confirm
python3 mcuboot.py reset
FLY_MCUBOOT_VERSION=3.0.0+0 ./build.sh make_img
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

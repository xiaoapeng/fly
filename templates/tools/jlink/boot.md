# Flash and inspect a signed release

With RTT enabled, run these commands in the project directory. On Windows use `build.bat` in place of `./build.sh`.

```sh
./build.sh make-img
./build.sh flash-run --via jlink
./build.sh log --via jlink
```

`./build.sh log --via jlink` reads APP RTT. On bare metal, look for `boot ok`. With NanoSig, look for `[APP] MCUboot version 1.0.0+0 state=confirmed`.
Close the reader before opening a different session or programming the board.

To see BOOT startup, swap, rollback or rejection messages, extract the matching **default**
J-Link ZIP under `image/exports/jlink/default/`. In the extracted directory, run
`./log.sh --partition BOOT` or `./log.sh --partition APP` (Windows: `log.bat --partition BOOT`
or `log.bat --partition APP`). Each session appends to `log.txt`. The APP-only ZIP has no BOOT symbols.

## Flash an APP-only release

Use `./build.sh make-img app-only` then `./build.sh flash-run app-only --via jlink` only if the target
already has the exact BOOT binary required by the archive. J-Link reads it back before writing APP.

## Export a verified archive

To re-export a J-Link ZIP without a private key, use
`./build.sh make-img --via jlink --artifact <path-to-manifest.json>`. Replace the placeholder
with the path to the original archive's `manifest.json`. Keep its files together. The export
uses imgtool 2.5.0 and the archived public key to verify the signed image.

An existing standalone J-Link ZIP keeps the launchers it was exported with. Re-export the
original archive to use the current launchers.

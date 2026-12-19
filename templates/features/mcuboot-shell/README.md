# Send a signed APP over RTT

Start with a confirmed image running on the board. Prepare the next version of
`APP.signed.bin` using the same signing key and flash layout. See the MCUboot
guide in this project's `mcuboot/README.md` for packaging and trial confirmation.

1. Put a build of `rtt-shell` with `run` support on your `PATH`. From the project
   directory, run `./build.sh log --via jlink` or `build.bat log --via jlink`. Use `fw status` to check
   the running version and confirm that the board is ready.
2. Press `Ctrl+]` for the local prompt. Replace the path below with the new
   signed image. Wait for `ready` and the byte count.

   ```text
   run python3 fw_send.py /path/to/APP.signed.bin
   ```

3. In the device console, run the exact `fw test` command printed by the sender.
   Wait for `OK` and `state=pending`. **Send the printed `fw reset` command once.**
   A reset can interrupt the reply. A second reset before confirmation triggers
   rollback. If the RTT address changes, reopen the log session for the new APP.
4. Check the new version and `state=confirmed`. An unconfirmed trial rolls back
   on the next reset.

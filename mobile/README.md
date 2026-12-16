# AgentCare mobile (Expo SDK 57)

## Run it (USB, no Wi-Fi needed)
1. Start the backend in another terminal: `scripts\run.bat` (project root).
2. Phone: USB debugging on, cable connected, **Expo Go** installed and up to date (must support SDK 57).
3. In this folder, once: `npm install`. Then: **`npm run android`** (or double-click `run-usb.bat`).
   It creates the USB tunnels (`adb reverse` for 8081 and 8000), starts Metro and opens Expo Go.

If Expo Go shows an error, keep Metro running, open a second terminal in this folder and run **`npm run doctor`**
(or `doctor.bat`). It repeats what Expo Go does and tells you which step fails.

## What changed (fix for "Failed to download remote update")
The old command `expo start --localhost` makes Metro listen on the *name* "localhost". Node resolves that name
itself, and on many Windows setups it picks IPv6 (::1) only, while the adb tunnel and Expo Go connect over
IPv4 (127.0.0.1). The connection is refused and Expo Go reports the download error.
`npm start` now makes Metro listen on all addresses and tells the phone to use 127.0.0.1 (`tools/start.js`).

Do not use `scripts\mobile.bat` from the old project (it still calls `--localhost`). Use `run-usb.bat` here,
or change its last line to `call npm run android`.

## Other options
* Wi-Fi instead of USB: `npm run wifi`, open the `exp://<PC-IP>:8081` address (phone and PC on the same network,
  allow Node.js in Windows Firewall). Keep `adb reverse tcp:8000 tcp:8000` so the app still reaches the backend.
* Backend on another address: `EXPO_PUBLIC_API_URL=http://<ip>:8000` (see `src/config.ts`).
* Type check: `npm run typecheck`.

## Honest limits
Tested on Linux: Metro serves the manifest and the 4.1 MB Android bundle on 127.0.0.1, the doctor reports
real build errors, strict TypeScript passes. Not tested: Windows, a real phone, or an IPv6-only `localhost`
(the cause above comes from reading the Expo CLI source and from your refused 127.0.0.1 request, not from
reproducing it). If it still fails, run `npm run doctor` and send its full output.

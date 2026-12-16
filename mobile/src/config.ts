/**
 * Where the AgentCare backend lives, as seen FROM THE PHONE.
 *
 * USB (recommended):  run  adb reverse tcp:8000 tcp:8000  once per cable connection (scripts/adb_reverse.*)
 *                     -> the phone's "localhost:8000" is tunnelled to your computer's backend.
 * Wi-Fi instead:      set EXPO_PUBLIC_API_URL=http://<your-computer-LAN-IP>:8000 and start the backend with
 *                     HA_HOST=0.0.0.0  (and allow the port in your firewall).
 */
export const API_BASE: string = (process.env.EXPO_PUBLIC_API_URL ?? 'http://localhost:8000').replace(/\/+$/, '');

# UB200 Android 1.0.0 — installation guide

## Release details
- Application: UB200
- Android package: `com.ub200.app`
- Version: `1.0.0` (version code `4`)
- Minimum Android version: Android 8.0 (API 26)
- Distribution: signed APK attached to the official GitHub Release

## Download
1. Open the official releases page: https://github.com/apsteve96-svg/ub200-football-intelligence/releases
2. Select **UB200 Android 1.0.0**.
3. Download `UB200-Android-1.0.0-release.apk`.
4. Download `SHA256SUMS.txt` as well if you want to verify the downloaded APK.

Only install an APK attached to the official repository release. Do not install APKs sent by unknown accounts or mirrored on third-party sites.

## Install on Android
1. Open the downloaded APK from the Downloads notification or the Files app.
2. If Android asks, allow the browser or file manager to install unknown apps for this installation.
3. Return to the installer and tap **Install**.
4. When installation finishes, tap **Open**.
5. You can disable the temporary “Install unknown apps” permission again in Android Settings.

If an older UB200 build is already installed, install the new signed release over it. Android will only accept an update signed with the same production signing key. If Android reports a signature conflict, do not uninstall the existing app until its local data has been backed up.

## First launch and connection
1. Open UB200.
2. Open **Paramètres et diagnostic**.
3. Confirm the API URL is `https://ub200-api.vercel.app`.
4. Enter the UB200 API token supplied privately by the project owner; never share it in a public message or screenshot.
5. Tap **Tester la connexion et charger les données**.
6. Check the API status and last refresh time, then open **Matchs** and select a match to inspect its analysis.

Notifications are optional. Android may request permission before showing match alerts.

## Verify the download
On a computer with SHA-256 tools, run:

```bash
sha256sum -c SHA256SUMS.txt
```

The checksum file must be in the same directory as the APK. The release also includes build information and signature verification evidence.

## Troubleshooting
- **App not installed:** confirm Android 8.0 or newer, sufficient storage, and that the APK came from the official release.
- **Signature conflict:** the APK was not signed with the same key as the installed copy. Do not uninstall until local data is backed up.
- **API unavailable:** check the network, API URL, and API token. The app can show cached data, but stale data must not be treated as current.
- **No analysis:** the prediction engine can abstain when the available history, freshness, calibration, or market evidence is insufficient.

## Responsible use
UB200 provides statistical estimates, not guaranteed outcomes. No result or profit is guaranteed. Betting is restricted to adults and may be regulated or prohibited locally. Check applicable laws and use the service responsibly.

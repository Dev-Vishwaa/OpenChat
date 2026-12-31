# OpenChat on Android and Windows

## Windows

Run [start.bat](../start.bat) for the regular OpenChat desktop session in Brave. Leave Docker Desktop running for Bots and the tools that use containers. The desktop app works independently of the phone.

## Android 8 or later

[OpenChat.apk](https://github.com/Dev-Vishwaa/OpenChat/releases/latest/download/OpenChat.apk) is a signed companion for your PC. Download it from [GitHub Releases](https://github.com/Dev-Vishwaa/OpenChat/releases/latest) and place it in the project root before running the USB helper. It opens the live OpenChat interface in a Brave Custom Tab. The same conversations, bot workspace, files and activity are available through your running PC. The phone does not run the Python server, Docker or models. The app icon opens a connection guide when your PC is unavailable.

1. Install **Brave Browser** on your phone. Use the stable version.
2. Connect the phone with a data-capable USB cable. Enable USB debugging in Android Developer options and unlock the phone. Only authorize a PC you trust.
3. Run [OpenChat Android.bat](../OpenChat%20Android.bat) on the PC. Approve the phone's USB prompt and installation prompt if shown. If the first attempt stops for authorization, run the same file again after approving. This helper installs or updates the APK, starts OpenChat if needed, and opens it with a single-use sign-in link.
4. Keep USB connected and OpenChat running. To reconnect after unplugging or restarting either device, run the helper again. The same steps work with one local Android emulator that has Brave installed.
5. Run [Disconnect Android.bat](../Disconnect%20Android.bat) before unplugging to close the two OpenChat USB mappings and the helper's ADB server. You can then turn off USB debugging. The PC app stays open.

If a pairing screen appears, rerun the helper or enter the backup pairing code shown by the PC launcher. Never enter an NVIDIA or Gemini key as a pairing code. The launcher ticket is valid for 60 seconds. Installing the APK by itself does not create a USB connection.

## What the helper does

- Selects one authorized device. Disconnect other phones and close other Android emulators before launching.
- Checks the APK against [its SHA-256 file](OpenChat.apk.sha256). Uses the Android package installer with update mode. It does not uninstall apps or erase data.
- Uses project-local Android platform tools and a separate ADB server on port 5047. It forwards phone loopback ports 8000 and 5187 to the PC over USB. The PC server remains bound to loopback. No firewall or LAN configuration is needed.
- Uses the same one-time login as the desktop launcher. No provider key or chat history is bundled into the APK. Normal chat requests use the providers configured on the PC. Brave on the phone manages its own site permissions, session cookies, preferences and downloads.
- If Android opens the guide instead of the chat, verify the cable, PC server, USB authorization, Brave installation, and unused ports. The helper expects default PC ports. For a failed Bots connection, start Docker on the PC and retry Bots.

## Maintenance

The APK targets Android API 36 and requires API 26 or later. The package is `app.openchat.companion`. Run `python -B -m unittest android.test_connect` in the checkpoint to check the installer logic. These tests simulate USB and do not install anything.

Use `python -B android/build.py` from this same Windows account to rebuild. The local SDK folders in `android/.tools` contain Android platform 36 revision 2, build tools 36.0.0 and platform tools 37.0.3. The build uses the installed JDK. It compiles resources, builds DEX bytecode, aligns the APK, signs and verifies it, checks its launcher and permission list, and writes the APK and checksum. Increment the version code in the Android manifest before distributing updates.

Keep the entire private `android/.release-key` folder backed up securely. The same signing key is needed to update an installed copy. Keep the signing, USB and build folders private. Copy only the APK if you need the installable file.

## Verification limit

The APK has passed Android SDK signature, alignment and package checks. The USB connection and Android operating system prompts require a real phone or configured emulator. Mobile Brave verification on the PC uses a simulated USB transport.

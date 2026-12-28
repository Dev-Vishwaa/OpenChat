# Android 1.3.0 verification

The signed release was installed on the Android 15 OpenChatQA emulator. The certificate matches 1.2.0. An in-place upgrade test during development preserved the bot conversation, mode and Android Keystore setting. The final build requires Android 9 or newer and only requests the Internet permission.

- [Live Android story test](storybook/result.json) used Creative Head, NVIDIA Nemotron 3.5 Lightning and keyless Pollinations. The verified release hash is stored with the result. The run finished in 256 seconds with six chapters, 3,289 words, three pictures and one file. The test saw 300 different live counter values and no draft attachment. After reopening the conversation there was one file card.
- [Writing checkpoint](writing.png) and [illustration progress](illustration-wait.png) show the visible stages on the emulator.
- The generated test PDF contained ten pages, a linked contents page with six correct chapter destinations and three distinct pictures on pages 1, 4 and 7. All pages were visually inspected.
- [Standalone image](standalone-image.txt) verified that a 768 × 768 image could be saved on a clean installation with zero stored keys.
- [Android device checks](device.txt) recorded 45 passes including chapter recovery, a cancelled image wait, search, Office previews, databases, timers and offline checks of all five bots and their group.
- Brave exercised the release assets on 30 theme and viewport combinations. Independent readers checked image objects in PDF, DOCX and PPTX with locally supplied test art. These were offline export tests. Optional Cloudflare and NVIDIA image endpoints were not tested live. The live story used real provider traffic. The Android test credentials were removed.

[APK checksum](../../../OpenChat-Standalone.apk.sha256)

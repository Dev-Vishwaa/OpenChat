# OpenChat Android 1.1.0 search verification

Both modes passed live on the signed [standalone APK](../../../OpenChat-Standalone.apk) in a local Android 15 emulator. The app used NVIDIA Nemotron 3.5 Lightning for model calls. The only configured credential was the NVIDIA key. The test cleared the emulator's app data afterward. No desktop OpenChat service was involved.

| Live run | Time | Result |
| --- | ---: | --- |
| [Web Search](search/result.json) | 9.239 s | Read and cited four pages. All four passages supported February 18, 2021 and Jezero Crater for the Perseverance landing. |
| [Deep Search](deep/result.json) | 21.812 s | Planned three searches and cited five distinct pages. The comparison covered the Hubble and Webb mirror diameters (2.4 m and 6.5 m), infrared observations and Webb's orbit near L2. |

## How the app found sources

Google returned no usable links and DuckDuckGo was unavailable on this network. Web Search found results through Brave's public website and read NASA, Royal Museums Greenwich, National Geographic and Wikipedia. Deep Search used Bing RSS and Wikipedia to locate relevant pages and read NASA and Wikipedia. Both Android modes start with the same public search providers as PC and include additional fallbacks. Public services can rate-limit requests, and timings vary by network.

## Verification

- [Automated checks](verified.txt) matched the installed release digest to each live run, checked that citation numbers referred to pages the app read, and matched key facts to retrieved passages. This check covers selected facts only.
- [Upgrade test](upgrade.txt) confirmed a version 1.0.0 bot chat, selected mode and encrypted test setting survived an in-place installation of 1.1.0.
- Offline checks passed for [38 Android cases](../device-checks.txt), [14 browser and document cases](../brave.txt) and [9 generation checks](../constraints.txt). The emulator's PDF viewer logged Helvetica font warnings during the passing preview tests.
- APK inspection found no Brave subscription endpoint, subscription header, Brave key field, embedded provider keys or live test harness. The [SHA-256 checksum](../../../OpenChat-Standalone.apk.sha256) is `5f82048671d85bc098a6aff40300a336ee9897e4e4c3ef9dff250fbe5f022c45`.

These live runs cover NVIDIA on one emulator and network. They do not establish performance on physical phones or verify Gemini.

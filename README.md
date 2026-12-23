# MusicDLer

English | [简体中文](README.zh-CN.md)

A music search and download tool with independent Windows desktop and native Android applications.

## Features

- Search NetEase Cloud Music, QQ Music, Migu, Kuwo, and Qianqian. Results load on demand, with 10 tracks per page and a maximum of five pages.
- Choose quality profiles supported by each source. Lossless is selected by default; unavailable profiles fall back to lower qualities, down to standard 128 kbps.
- NetEase supports Hi-Res, enhanced audio (`jyeffect`), and master quality (`jymaster`). Downloaded audio is checked for its actual encoding parameters and duration.
- Encrypted formats that the application cannot decrypt are excluded from quality options.
- Keep searching while downloads run, with up to 10 tracks processed concurrently.
- Preview search results at the currently selected quality. The play button becomes a stop control while playing.
- Save tracks as `Song Title-Artist Name`, with available title, artist, album, year, embedded lyrics, and cover artwork tags. Lyrics are also saved as `.lrc` files.
- When a source provides Chinese translations, English lyrics are saved as two lines with the same timestamps.

## Project Structure

| Path | Contents |
| --- | --- |
| `musicdl-windows/` | Python / Tkinter desktop application and PyInstaller packaging |
| `musicdl-android/` | Native Android application built with Kotlin and Jetpack Compose |
| `build-musicdl.ps1` | Combined Windows ZIP and Android APK build entry point |

The two applications have separate codebases and build scripts. Building either application does not require the other application's runtime.

## Build for Windows

Requirements: Windows x64 and Python 3.12.

```powershell
cd musicdl-windows
.\build.ps1 -InstallBuildDependencies -CreateZip
```

Output: `musicdl-windows/dist/MusicDLer-Windows-x64-Portable-1.5.0.zip`.
Extract the entire archive and run `MusicDLer.exe`. Keep the adjacent `_internal` directory in place. The portable application includes its runtime; Python does not need to be installed on the destination computer.

See the [Windows usage notes](musicdl-windows/README.txt) for details in Chinese.

## Build for Android

Requirements: JDK 17 and Android SDK Platform / Build Tools 35. Set `JAVA_HOME` and `ANDROID_HOME`. Android 10 (API 29) or later is required to run the application.

```powershell
cd musicdl-android
.\build.ps1
```

Output: `musicdl-android/dist/MusicDLer-Android-1.0.0.apk`, with a SHA-256 checksum file.

The first build creates a local release signing key. Keep `release-signing.jks` and `signing.properties` securely and reuse them for subsequent updates. Signing keys, passwords, local configuration, build outputs, caches, and downloaded music are excluded from this repository.

For the existing development-signed test device, use `-UseTestCertificate` to build a compatible Release APK. Its certificate differs from the independently signed distribution APK.

See the [Android project notes](musicdl-android/README.md) for implementation and device testing details in Chinese.

## Build Both Applications

Run from the repository root:

```powershell
.\build-musicdl.ps1
```

The script collects the Windows ZIP and Android APK into `musicdl-releases/`. Use `-SkipWindows` or `-SkipAndroid` to build only one platform.

## GitHub Actions Packages

The [Build Windows and Android workflow](https://github.com/stephenwang1011/MusicDLer/actions/workflows/build.yml) runs automatically on pushes to `main` and tags starting with `v`. You can also start it from **Actions → Build Windows and Android → Run workflow**.

The Windows and Android builds run independently. Download `MusicDLer-Windows-x64-*` and `MusicDLer-Android-*` from the workflow run's **Artifacts** section. Packages are retained for 30 days; test reports are retained for seven days.

Pushing a tag starting with `v` also publishes a [GitHub Release](https://github.com/stephenwang1011/MusicDLer/releases) after both builds succeed. Each release uploads exactly two application attachments: **Android APK and Windows portable ZIP**. For source code, use GitHub's automatically generated **Source code (zip)** link; no duplicate source archive is built or uploaded. Checksums are verified internally and are not published as release attachments. Ordinary pushes to `main` and manual runs on a branch only upload Actions artifacts. Release attachments are not subject to the Actions artifact retention period.

```powershell
git tag v1.0.0
git push origin v1.0.0
```

Choose a new tag for each new release. Rerunning a tagged build updates its existing release attachments. The combined release tag and the individual platform app versions are managed independently.

For Android releases with a stable signing identity, configure all four repository **Settings → Secrets and variables → Actions** secrets:

| Secret | Value |
| --- | --- |
| `ANDROID_KEYSTORE_BASE64` | Base64-encoded release keystore file |
| `ANDROID_STORE_PASSWORD` | Keystore password |
| `ANDROID_KEY_ALIAS` | Signing key alias |
| `ANDROID_KEY_PASSWORD` | Signing key password |

Keep using the same keystore for APK updates. Without these secrets, CI produces a test-certificate Release APK; its signing identity may change across runs, so it is not intended for reliable in-place upgrades. Providing only some of the secrets fails the build rather than silently changing signing mode. Signing files are never uploaded as artifacts.

## Tests

Windows regression tests:

```powershell
cd musicdl-windows
python -m unittest -q test_backend test_progress test_tagging test_sources test_quality_options test_fallback test_pagination test_download_tasks
```

Android unit tests and Release lint:

```powershell
cd musicdl-android
.\gradlew.bat :app:testDebugUnitTest :app:lintRelease
```

Ordinary tests use local fixtures. Optional live checks depend on external source availability; see the platform documentation for instructions.

## Upstream and Licensing

Source protocols are based on [CharlesPikachu/musicdl](https://github.com/CharlesPikachu/musicdl) 2.14.2, licensed under PolyForm Noncommercial 1.0.0. Packaged redistribution is also subject to the upstream project's additional instructions. Dependencies retain their respective licenses; see the third-party notices included in each platform directory.

Source availability and track permissions can change. A selectable quality profile does not guarantee that every track is available at that quality. Reported sample rates and bit depths describe the downloaded files and do not independently establish the provenance of an original studio master.

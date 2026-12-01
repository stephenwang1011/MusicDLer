# Verification Record

## Enhanced Quality Profiles: 2026-11-27

- Added Netease jyeffect and jymaster to both source-specific menus. Enhanced profiles require explicit provider-level confirmation plus actual high-resolution lossless file validation. Downward fallback preserves the original request and reports the verified actual profile.
- Android: 27 offline tests passed, two optional live tests skipped; Release lint passed. Windows: 78 full-suite tests passed, then the additional encrypted-format regression passed with its 15-test module. Packaged Windows executable passed all 22 self-checks.
- Computer-side live checks of Xiao Zhan's Yi Xiang Tian Kai (Netease ID 3440528000) fully retrieved jyeffect: 72,987,124 bytes, 24-bit/96 kHz, 197.344 seconds; jymaster: 120,153,132 bytes, 24-bit/192 kHz, 197.344 seconds. These are file-header measurements, not independent proof of original studio mastering quality.
- QQ and Kuwo higher-profile metadata was inspected, but no playable enhanced file was verified under the current anonymous access. Migu and Qianqian did not return the exact original recording within the tested search bounds. No unsupported or undecryptable encrypted-only profile was added to either menu.
- Rebuilt Windows ZIP and both signed Android Release variants in ../musicdl-releases/2026-11-27-master-quality/. CRC, signatures, embedded profile constants and delivery hashes were checked. Existing version numbers remain unchanged.
- Installed the device-compatible Release APK with install -r on device 2410DPN6CC. Pulled the installed base.apk and verified SHA-256 ff63fb5455ddc950a70124ded78b90e8e24364d40c104fd5e4515a48b059c94f against the delivered APK. MainActivity launched successfully. New master-profile downloading has not yet been exercised on the phone.

## Hi-Res Fix Verification: 2026-11-27

- Android offline tests: 23 passed; two optional live tests skipped. Release lint and device-test Kotlin compilation passed.
- Local HTTP fixtures verify that a mislabeled 16-bit FLAC does not bypass later 24-bit / 96 kHz candidates at the same requested tier. Coverage includes Netease official and alternate endpoints, QQ official-to-alternate resolution, official HTTP errors, cancellation, and downward fallback after all Hi-Res candidates fail.
- Requested and verified actual quality are stored separately. Restart preserves both; older records without actual quality are labeled as requests, without claiming a verified result.
- Windows full suite: 73 passed, including complete download, file verification, tagging and publication with rejected 16-bit audio followed by valid 24-bit audio; all-invalid Hi-Res downgrade; stale cached audio; QQ alternate selection. Saved-file logs include verified lossless bit depth and sample rate.
- These checks use synthetic audio and local HTTP responses. No new real-song Hi-Res download, APK/ZIP packaging or device installation was performed in this fix.

## Package Rebuild: 2026-11-27

- Rebuilt Windows `MusicDL-Windows-x64-Portable-1.5.0.zip` and both Android Release APKs from the fixed sources. Version labels are unchanged; this rebuild is grouped in `../musicdl-releases/2026-11-27-hires-fix/`.
- Windows: 73 tests passed again, packaged executable self-test passed, ZIP CRC and EXE hash matched the build manifest, and embedded backend code contains the new validation/retry path. ZIP size: 45,220,946 bytes; runtime data and Downloads directories are excluded.
- Android: Release validation and R8/resource shrinking completed. Both APKs are 2,783,035 bytes, pass v2 signature verification, are non-debuggable, and contain the new actual-quality persistence and fallback messages.
- The device-compatible APK certificate matches the existing debug APK certificate; the independently signed distribution APK uses a separate Release certificate. Both retain the existing keys.
- Delivered package sizes and SHA-256 values are in the dated folder's `packages.json` and per-package `.sha256` files. Phone installation and new live-song Hi-Res verification were not performed.

## Earlier Delivery Record

Date: 2026-11-26. Workspace: `D:/young/work/hack/musicdl-android`.

## Confirmed

- Debug and Release compilation completed successfully with JDK 17, AGP 8.7.3, Kotlin 2.1.0 and SDK 35.
- Offline tests: 15 passed. Two optional live tests are skipped during ordinary builds.
- Explicit live test run: all 17 tests passed, including five-source searches and a full Netease download.
- Searching for 谢霆锋 returned 10 results from each of Netease, QQ, Migu, Kuwo and Qianqian. The observed host-side search times were 132-378 ms; these are one-run measurements, not a latency guarantee. Qianqian returned catalog recommendations for this query; exact artist matching is not guaranteed by that upstream response.
- 我的亲爱 / 黎明 downloaded as a complete FLAC: 261 seconds, 16 bit, 44.1 kHz, 31,362,483 bytes. The user also confirmed successful download and playback on the phone.
- Five Android device tests passed on model 2410DPN6CC / API 37: four-format tag round trips; MediaStore collision handling and LRC; ten parallel transfers and rejection of the eleventh; cancellation; downward fallback and file publication; UI navigation and themed rendering.
- Release lint completed with zero errors. Remaining warnings include pinned dependency versions, protocol-required AES/ECB and deliberately synchronous pending-file recovery records.
- The device-compatible Release APK passes APK Signature Scheme v2 verification and has exactly the same signing certificate as the installed development APK. It is a Release build with shrinking enabled, signed with the development certificate for local update compatibility.
- `build-musicdl.ps1` passes PowerShell syntax parsing. Its Windows build invocation has not been rerun in this task; the existing Windows project was read for reference and left unchanged.

## Final Layout And Installation

- Music source and quality selectors both use `Modifier.weight(1f)` with a 10 dp gap.
- Android quality names omit kbps; each source starts at lossless and can fall back downward.
- Device-compatible package: `dist/MusicDL-Android-1.0.0-device-release.apk`, 2,783,035 bytes.
- Final Release installation and equal-width device smoke check are pending reconnection: ADB reported no connected devices at the last installation attempt.

## Boundaries

- Full real-song download was verified for Netease. The other four sources have live search and fixture normalization coverage, but their full real-song download paths have not all been verified on device.
- The earlier alternate endpoint returned a 30-second MP3 labeled as FLAC. It was rejected, and working alternates were added without disabling TLS verification.
- Background downloads use a foreground data-sync service and remain subject to Android and manufacturer limits. Force-stop/process termination is represented as an interrupted task on next launch.
- The private release signing key and passwords remain in ignored local files. The separately signed distribution APK cannot overwrite a development-signed installation.

This guide is for NeuG Dart SDK maintainers. See the [README](README.md) for basic application usage. Validate the SDK on the host before preparing mobile native libraries, and regenerate the Dart bindings whenever C API declarations change.

First, prepare a working NeuG library for macOS or Linux. Host-side validation means running SDK tests on the development computer, not in a mobile emulator. The standalone CI uses the published Linux x86_64 Lite C library. NeuG core runs the [mobile integration tests](https://github.com/alibaba/neug/blob/main/.github/workflows/mobile.yml) against this repository’s main branch. The [mobile release workflow](.github/workflows/release.yml) lives here.

Install Dart 3.10 or later and the dependencies required to build NeuG C++. For source builds, clone this repository into `dart-sdk/` under the NeuG repository. From the NeuG root, run:

```sh
cmake -S . -B build \
  -DNEUG_LITE=ON \
  -DBUILD_COMPILER=ON \
  -DBUILD_PYTHON=OFF \
  -DWITH_MIMALLOC=OFF
cmake --build build --target neug --parallel 2
```

This builds the Lite engine and C API in the shared root `build/` directory. `BUILD_COMPILER=ON` retains query parsing and compilation, `BUILD_PYTHON=OFF` disables Python bindings, and `WITH_MIMALLOC=OFF` uses the system allocator.

Then install Dart dependencies and run the tests and example:

```sh
cd dart-sdk
dart pub get
dart test
dart run example/main.dart
```

The example uses a temporary database by default and prints a row containing ID `1` and a name with Unicode characters and an apostrophe. Supply a directory to test persistence and reopening:

```sh
dart run example/main.dart /tmp/neug-dart-demo
```

The SDK first looks for the native library under `native/<target>/`. For macOS / Linux host development with a matching operating system and CPU architecture, it falls back to the repository's `build/src/libneug.dylib` or `build/src/libneug.so` if the staged library is absent. If you previously staged a library manually, update that copy after rebuilding.

For Android, follow the [build guide](https://github.com/alibaba/neug/blob/main/scripts/README.android.md). The build script stages the library automatically. To stage an existing native library manually, run the appropriate command from the SDK directory:

```sh
python3 tool/stage_library.py android_arm64 /path/to/android/libneug.so
python3 tool/stage_library.py ios_arm64_device /path/to/iphoneos/libneug.dylib
python3 tool/stage_library.py ios_arm64_simulator /path/to/iphonesimulator/libneug.dylib
```

The staging tool copies files to `native/<target>/` and writes `libraries.json`. The Android x86_64 target is `android_x64`. Host builds use `macos_arm64`, `macos_x64`, `linux_arm64`, or `linux_x64`. For custom builds, append any companion shared libraries to the command. Flutter bundles the files listed in the manifest.

Dependency names and loader paths must be configured correctly during native compilation. The staging tool checks file existence, suffixes, and duplicate names; it does not verify that a binary actually matches the selected target.

When an application is built, `hook/build.dart` runs automatically to select and bundle libraries for the target. This is a build hook: a script invoked as part of the build. Applications do not need manual library loading or a Kotlin / JNI or Swift wrapper for database calls.

For host debugging, an application's `pubspec.yaml` can override library selection. Relative paths are resolved from the directory containing that pubspec:

```yaml
hooks:
  user_defines:
    neug:
      library: /absolute/path/to/libneug.dylib
```

Use `native/<target>/` for multi-platform builds. After changing the library selection location, clear the application's build cache before rebuilding.

The following input, output, and resource-management rules apply when integrating or troubleshooting the SDK.

Parameters use `Map<String, Object?>`, with names that omit `$`. Supported values are null, bool, String, int, finite double, List, maps with string keys, and BigInt within the 64-bit range. BigInt represents integers beyond the usual signed range; the accepted overall range is `-2^63` through `2^64 - 1`.

The SDK snapshots parameters when a query is called. Later changes to the original list or map do not affect that query. NaN, infinity, cyclic references, out-of-range integers, and unsupported objects cause `ArgumentError`. Pass dates as millisecond counts or strings as required by the query. The engine infers parameter types, so a JSON-encodable value must still match the query's expected type.

`query()` returns `NeugResult` with `columns` and `rows`. Columns provide names and `NeugType` values; rows contain the data. Empty results retain column metadata. Results are copied into Dart memory, are read-only, and remain valid after the database closes.

| NeuG result type | Dart value |
| --- | --- |
| NULL, BOOL, STRING | null, bool, String |
| Signed integers, UINT32 | int |
| UINT64 | int within the signed range; otherwise BigInt |
| FLOAT, DOUBLE | double; results may contain NaN or infinity |
| DATE, TIMESTAMP | int milliseconds since 1970-01-01 00:00:00 UTC; convert to DateTime as needed |
| INTERVAL | String provided by the engine |
| LIST, TUPLE | Read-only List |
| STRUCT, NODE, RELATIONSHIP, PATH, OBJECT | Read-only Map, with nested values converted using the same rules |

Graph results preserve C API fields: nodes include `_ID` and `_LABEL`; relationships also include `_SRC_ID` and `_DST_ID`; paths include `nodes`, `rels`, and `length`. Do not use internal IDs as persistent business keys. The SDK currently materializes complete results; use LIMIT to bound large queries.

Operations on a database execute sequentially. During a transaction, ordinary queries from other tasks wait for the entire transaction. Use `tx` inside the callback and await every operation. Do not retain `tx` for use after the callback. If rollback succeeds, the original application exception and stack are rethrown. If rollback also fails, `NeugTransactionException` retains both errors.

`close()` waits for queued operations and rejects new queries. If closing fails while the underlying database remains open, resolve the failure and retry. Repeated close calls are safe after successful closure. Applications must explicitly await close rather than relying on garbage collection or process exit.

When C API function declarations change, regenerate the Dart bindings. `lib/src/bindings_generated.dart` is generated from `include/neug/c/neug.h` and describes C function names, arguments, and return types to Dart. Update the header and regenerate instead of editing the generated file manually.

Generation requires libclang. If the SDK is outside the NeuG source tree, set `NEUG_ROOT` to the NeuG checkout and stage a host library first. From the SDK directory, run:

```sh
dart run tool/generate_bindings.dart
dart format lib hook tool test example integration_test
dart analyze
dart test
```

### Package the mobile SDK

NeuG core calls this repository's **Release NeuG Dart** workflow after publishing
the core SDKs and extensions. The workflow builds four mobile libraries from the
released core commit and packages them with the Dart sources from the workflow
commit. It sets the version in the archived `pubspec.yaml` from `NEUG_VERSION`
and records both commits in `manifest.json`. No version bump in this repository
or separate pub.dev upload is required.

The workflow unpacks the archive and runs the example on an Android emulator
and an iOS simulator. Only a published NeuG release can upload the tested archive
and SHA-256 file to GitHub Releases. For a dry run, select **Run workflow** in this
repository and enter a NeuG core ref that contains the mobile build scripts.
The dry run keeps the files as workflow artifacts.

To reproduce packaging locally, use clean checkouts and stage all four targets
under `native/`. The tool imports archive validation helpers from the core checkout.
It expects this repository in `dart-sdk/` under NeuG by default. For a separate
checkout set `NEUG_ROOT` to the absolute path of the core repository.
From the Dart SDK directory, run:

```sh
python3 tool/package_mobile.py build
python3 tool/package_mobile.py verify --extract-to /path/to/new-directory
```

The archive and checksum are in the core checkout's `build/mobile-dist/`.
Set `NEUG_DART_SDK` to the extracted package directory to test it below.

### Run the mobile integration tests

Build and stage the native library for your emulator or simulator using the
[mobile quickstart](https://github.com/alibaba/neug/blob/main/doc/source/reference/dart_api/index.md). From the Dart SDK
repository root, prepare a fresh copy of the example. The script copies the
[integration tests](integration_test/neug_mobile_test.dart) into the generated
Flutter project and analyzes them there. By default the app uses this checkout.
For a release check, set `NEUG_DART_SDK` to the absolute path of the unpacked
SDK before running the same script.

```sh
bash integration_test/prepare.sh ../neug_mobile_test
cd ../neug_mobile_test
flutter devices
device_id='replace-with-the-id-from-flutter-devices'
flutter test integration_test/neug_mobile_test.dart -d "$device_id" --reporter expanded
```

The first test starts the documented app and checks its FTS and BFS output after
reopening the database. The second cancels a transaction after a write, then
queries the same database to verify that only the committed record remains.
The **Mobile SDK tests** workflow runs both cases on an Android x86_64 emulator
and an ARM64 iPhone simulator for relevant pull requests and manual runs.

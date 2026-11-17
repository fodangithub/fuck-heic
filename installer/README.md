# PhotoViewer installer

Builds a single-file NSIS installer around the `publish/` folder.

## Prerequisites

- .NET 9 SDK
- NSIS 3.x (`makensis.exe` on `PATH`, or installed at
  `C:\Program Files (x86)\NSIS\makensis.exe`)

## Build

From the repository root:

```powershell
powershell -ExecutionPolicy Bypass -File installer\build-installer.ps1
```

The script republishes the app and writes:

```text
installer\dist\PhotoViewerSetup-1.0.0.exe
```

Use `-SkipPublish` to rebuild the installer from an existing `publish/` folder.

## Installer behavior

- Per-user install under `%LOCALAPPDATA%\Programs\PhotoViewer`; no administrator
  rights required.
- Copies the complete self-contained `publish/` folder, including license,
  notice, source-offer, and 512x512 icon-reference files.
- Creates Start Menu shortcuts for PhotoViewer and Uninstall.
- Adds an Apps & Features / uninstall registry entry for the current user.
- Optional file-association registration for all supported formats:
  `.heic`, `.heif`, `.avif`, `.hif`, `.jpg`, `.jpeg`, `.jpe`, `.jfif`,
  `.png`, `.bmp`, `.gif`, `.tif`, `.tiff`, `.webp`, `.ico`, `.wdp`,
  `.jxr`, `.hdp`.
- Optional default-viewer step:
  - registers a `PhotoViewer.Image.1` ProgID, Open With entries, Default
    Programs capabilities, and supported types;
  - opens Windows Default Apps so the user can choose PhotoViewer.
  - Windows 10/11 protects default-app choices with per-user `UserChoice`
    hashes; the installer does **not** bypass that protection. The user must
    confirm defaults in Windows Settings.
- Uninstall restores previous per-extension defaults where they were saved,
  removes only PhotoViewer-owned association values/keys, and deletes the
  install folder.

## Command-line options

| Option | Meaning |
| --- | --- |
| `/S` | Silent install/uninstall |
| `/NOASSOC` | Do not register file associations |
| `/NODEFAULT` | Do not set/register defaults or open Default Apps |
| `/D=path` | Override install directory; must be the last parameter |

Examples:

```text
PhotoViewerSetup-1.0.0.exe /S
PhotoViewerSetup-1.0.0.exe /S /NODEFAULT
PhotoViewerSetup-1.0.0.exe /S /NOASSOC /NODEFAULT /D=C:\Tools\PhotoViewer
```

The uninstaller is available from the Start Menu and as
`Uninstall.exe` in the install folder. It also supports `/S`.

## Verification

`tests/installer_extensions_test.py` checks that the extension list in the NSIS
script stays in sync with `ImageDecoder.cs` and the Open dialog filter.

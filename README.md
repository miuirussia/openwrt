# OpenWrt for GL-MT3600BE, Cudy TR3000, and XR1710G

[OpenWrt SNAPSHOT r39969-26971fcf87](https://downloads.openwrt.org/snapshots/targets/mediatek/filogic/), Linux 6.18.71.

Includes LuCI with HTTPS and Russian translations, Outline, Forkop, WireGuard, AmneziaWG, iPhone USB tethering, modem and eSIM support, temperature monitoring, and zram swap. GL-MT3600BE also has fan control.

Fresh install defaults:

| Setting | Value |
| --- | --- |
| Hostname | `Beryl7` (GL-MT3600BE), `TR3000` (Cudy), `XR1710G` (Gemtek) |
| LAN | `192.168.69.1/24` |
| LuCI | **https://192.168.69.1** |
| Wi-Fi country | RU; Wi-Fi starts disabled |

Upgrades with saved settings preserve the existing hostname and LAN configuration.

## Build

Requires Docker with Compose. On Windows, use Docker Desktop with the WSL 2 backend and Linux containers.

Linux and macOS:

```sh
./build.sh
JOBS=8 ./build.sh                # Default: 4 jobs
```

PowerShell:

```powershell
.\build.ps1
$env:JOBS = '8'; .\build.ps1
```

If PowerShell blocks scripts, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`. In WSL, use `./build.sh`. Apple Silicon builds use amd64 emulation.

### Device selection

GL-MT3600BE is the default. Set `ROUTERFW_DEVICE` to select another device:

| `ROUTERFW_DEVICE` | Hardware |
| --- | --- |
| `glinet_gl-mt3600be` | GL.iNet GL-MT3600BE |
| `cudy_tr3000-v1` | Cudy TR3000 v1, 128 MB flash |
| `cudy_tr3000-256mb-v1` | Cudy TR3000 v1, 256 MB flash |
| `gemtek_xr1710g-ubi` | Gemtek / Brightspeed XR1710G, UBI |

The Cudy images use different flash layouts. Choose the profile matching the router's flash capacity.

```sh
export ROUTERFW_DEVICE=cudy_tr3000-v1  # Or cudy_tr3000-256mb-v1
./build.sh reset-sources
./build.sh
```

```powershell
$env:ROUTERFW_DEVICE = 'cudy_tr3000-256mb-v1'
.\build.ps1 reset-sources
.\build.ps1
```

Run `reset-sources` when switching devices. Downloads, ccache, signing keys, and exported builds are preserved. Unset `ROUTERFW_DEVICE` to return to GL-MT3600BE.

### Commands and output

Pass commands to `./build.sh` or `.\build.ps1`:

| Command | Action |
| --- | --- |
| `image` | Build the Docker image |
| `prepare` | Prepare OpenWrt sources |
| `configure` | Check the build configuration |
| `download` | Download package sources |
| `menuconfig` | Configure packages interactively |
| `shell` | Open Bash in the build directory |
| `make -j1 package/htop/compile V=s` | Build a single package |
| `reset-sources` | Remove sources and compiled files |

To save a menuconfig selection:

```sh
./build.sh menuconfig
cp artifacts/menuconfig.config configs/custom/menuconfig.config
```

In PowerShell: `Copy-Item artifacts/menuconfig.config configs/custom/menuconfig.config`.

Build output:

- GL-MT3600BE: `artifacts/SNAPSHOT/`
- Cudy 128 MB: `artifacts/SNAPSHOT-cudy_tr3000-v1/`
- Cudy 256 MB: `artifacts/SNAPSHOT-cudy_tr3000-256mb-v1/`
- XR1710G: `artifacts/SNAPSHOT-gemtek_xr1710g-ubi/`

Each successful build replaces that device's output directory. It contains firmware, APKs, configuration, and `SHA256SUMS`. The GL-MT3600BE sysupgrade image is at:

```text
bin/targets/mediatek/filogic/openwrt-mediatek-filogic-glinet_gl-mt3600be-squashfs-sysupgrade.bin
```

## Configuration

| Path | Edit to change |
| --- | --- |
| `configs/device/*.config` | Common image and build settings |
| `configs/packages/*.config` | Included packages |
| `configs/devices/<device>/*.config` | Device settings |
| `configs/custom/*.config` | Local overrides or saved menuconfig selections |
| `configs/kernel/*.config` | Linux kernel options |
| `configs/devices/<device>/kernel/*.config` | Device-specific kernel options |
| [files/etc/board.d/99-local-settings](files/etc/board.d/99-local-settings) | Default LAN address |
| `files/devices/<device>/etc/board.d/97-hostname` | Default hostname |

For example:

```config
CONFIG_PACKAGE_htop=y
CONFIG_PACKAGE_curl=y
CONFIG_PACKAGE_tcpdump=m
```

`=y` includes a package in the firmware; `=m` builds a separate APK. Keep exactly one device enabled. Use `configs/custom/` for overrides. Kernel fragments use Linux `CONFIG_*` names, without the OpenWrt `KERNEL_` prefix.

Editing `configs/` does not require `reset-sources`. After changing files in `packages/`, `apk/`, `files/`, `uci-defaults/`, `patches/`, or `openwrt.lock.json`, reset and rebuild:

```sh
./build.sh reset-sources
./build.sh
```

Save any source edits made inside Docker as patches before resetting.

For custom firmware files, packages, and patches:

| Path | Contents |
| --- | --- |
| `packages/<name>/` | OpenWrt package recipes |
| `apk/` | Prebuilt APKs or download descriptors |
| `files/` | Files to include in the firmware |
| `uci-defaults/` | Shell scripts to run on first boot and upgrade |
| `patches/openwrt/` | OpenWrt patches |
| `patches/feeds/<feed>/` | Feed patches |
| `patches/kernel/` | Linux patches |

These directories also accept `devices/<device>/` overrides. Place APKs and UCI scripts directly in the shared or device directory. UCI scripts must be safe to repeat and must not duplicate files in `files/etc/uci-defaults/`.

## USB internet

### iPhone

1. Enable cellular data and **Settings → Personal Hotspot → Allow Others to Join**.
2. Connect a data cable to the router's USB host port.
3. Unlock the phone and accept **Trust This Computer**.

`5gmodem` creates the WAN interface automatically. Existing uplinks have priority; adjust the interface metric in **Network → Interfaces** to prefer the phone. If it does not connect, check Trust and Personal Hotspot, then reconnect the cable.

### Cellular modem and eSIM

Insert the SIM, connect the modem by USB, and open **Modem → 5G Modem**. Set the protocol, APN, and SIM PIN as needed. Network settings are under **Network → Interfaces**.

The firmware supports QMI, MBIM, NCM, RNDIS/HiLink, and PPP/3G. Available features depend on the modem and its firmware.

Use the **eSIM** tab with a compatible modem and eUICC card. The firmware includes [lpac 2.3.0_p9-r1](https://github.com/fildunsky/lpac-build/releases/tag/v2.3.0-r4). Keep the stock `CONFIG_PACKAGE_lpac` disabled to avoid conflicting files.

## Included applications

| Application | LuCI location |
| --- | --- |
| Outline theme | System → System → Language and Style |
| Forkop | Services → Forkop |
| WireGuard and AmneziaWG | Network → Interfaces |
| 5G Modem | Modem → 5G Modem |
| Fan control (GL-MT3600BE) | System → Fan Control |
| Temperature status | Status page |

Outline is the default theme; Bootstrap is also available. Fan control uses the balanced curve. Kernel protection mode leaves CPU thermal protection active.

The image includes `sing-box-forkop` in the `base` variant, with prerelease updates enabled. For Phobos kernel relay settings, see [forkop-relay](packages/forkop-relay/README.md).

## Prebuilt APKs

Place `.apk` files in `apk/` or `apk/devices/<device>/`. Packages must support OpenWrt SNAPSHOT and `aarch64_cortex-a53` or `noarch`. Select their dependencies in `configs/packages/` or supply them as APKs.

To download a package during the build, create `apk/example.apk.txt`:

```text
https://example.com/example.apk
SKIP
glinet_gl-mt3600be
```

Replace `SKIP` with a SHA-256 checksum to verify the download. The optional third line lists device IDs separated by spaces. Omit it or leave it empty to include the package on all devices.

### Prerelease updates

Add `prerelease=true` as the final line to allow prereleases for any package:

```text
https://github.com/OWNER/REPO/releases/download/v1/example-1.0.apk
SKIP
prerelease=true
```

If the descriptor has a device selector, put the flag after it, on line four. The updater chooses the most recently published stable or prerelease version. Remove the flag to return to stable updates. It is enabled for `sing-box-forkop`.

### Updating packages

Requires Python 3 and apk-tools 3 or Docker. Set `ROUTERFW_APK` to use a specific APK executable.

```sh
./update.sh                          # Update URLs, filenames, and checksums
./update.sh --check                  # Check without writing
./update.sh /path/to/apk             # Use another descriptor directory
./update.sh --configs /path/to/configs
```

`--check` exits with 0 when current, 1 when updates are available, or 2 on error.

GitHub release URLs follow the latest stable version unless prereleases are enabled. Named releases such as `continuous` stay on that tag. Raw GitHub URLs follow updates within the same directory. Package variants, architectures, device selectors, and the prerelease flag are preserved. Filenames containing an OpenWrt version, such as `lpac-25.12.5-mediatek-filogic.apk`, stay within the same release series and target.

Missing dependencies or ambiguous downloads stop the update before any descriptors are changed. Add required dependencies to the configuration, then retry. Local `.apk` files are left unchanged. Set `GH_TOKEN` or `GITHUB_TOKEN` if you hit GitHub's API rate limit.

After updating APKs, run `reset-sources` and rebuild.

## Kernel modules

Use kernel modules from the same firmware build. Compatibility with official OpenWrt kmods has not been verified.

## GitHub Actions

[build.yml](.github/workflows/build.yml) builds all four profiles on pushes to `main`, `v*` tags, and manual runs. Firmware, packages, and checksums are published as prereleases:

- `main` updates the rolling `prerelease` release.
- `v*` tags create separate releases.
- Manual runs on other branches use `ci-<run>-<attempt>` tags.

[update.yml](.github/workflows/update.yml) checks APK updates daily at 03:23 UTC (06:23 Moscow). It commits updated descriptors and starts a build. Branch rules must allow the bot to push.

To keep the APK signing key across CI builds:

```sh
./scripts/generate-apk-key.sh
gh secret set APK_PRIVATE_KEY < .keys/private-key.pem
```

Alternatively, add `APK_PRIVATE_KEY` under **Settings → Secrets and variables → Actions** and paste the full PEM file, including its header and footer. Without this secret, each CI build generates a new key. Keep a backup of `.keys/private-key.pem`; never publish it.

## Checks

```sh
./build.sh configure
docker compose run --rm --entrypoint python3 builder -m unittest discover -s /inputs/tests
```

On Windows, use `.\build.ps1 configure`. Launcher checks run without Docker:

```powershell
.\tests\test_build_windows.ps1
```

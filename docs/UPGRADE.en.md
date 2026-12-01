# Upgrade

## System updates

Open Software Updater, or run `sudo apt update && sudo apt full-upgrade`. Restart after a kernel update.

## First-time setup

Only on an older release that has never used the APT archive (v0.11.0 or earlier), run these commands once on the tablet, then restart; a system already on the archive just runs `sudo apt update && sudo apt full-upgrade`.

```sh
wget -O erhai-archive-keyring_1.2_all.deb https://github.com/yzddmr6/onepluspad-2pro-mainline/releases/download/apt/erhai-archive-keyring_1.2_all.deb
sudo apt install ./erhai-archive-keyring_1.2_all.deb
sudo apt update && sudo apt full-upgrade
```

## Recovery

If the system fails to boot, reinstall using the [installation guide](FLASHING.en.md).

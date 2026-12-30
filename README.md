<center><div align="center">
<p><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/project/banner-mark.png" width="150" alt="Lockly GATTspeed"></p>
<h1>Lockly GATTspeed</h1>
<p>
  <a href="https://github.com/frozenmartini/Lockly-GATTspeed/releases/latest"><img src="https://img.shields.io/github/downloads/frozenmartini/Lockly-GATTspeed/latest/total?label=install&color=41BDF5" alt="Downloads of the latest release"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.11%2B-41BDF5" alt="Home Assistant 2026.11 or later">
  <img src="https://img.shields.io/badge/source%20code-MIT-green" alt="Source code: MIT">
</p>
</div></center>

Bring your Lockly smart lock into Home Assistant. Lock and unlock your door **directly over Bluetooth**, even when your internet is down.

## Supported locks

<center><div align="center">
  <a href="https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/supported-models.md">
  <picture>
    <source media="(min-width:626px) and (prefers-color-scheme:dark)" srcset="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/lock-lineup-wide-dark.svg">
    <source media="(min-width:626px)" srcset="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/lock-lineup-wide-light.svg">
    <source media="(prefers-color-scheme:dark)" srcset="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/lock-lineup-dark.svg">
    <img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/lock-lineup-light.svg" alt="Lockly locks and hubs that work with GATTspeed. Verified: Visage Zeno Series, PIN Genie Pro Zeno Series, Secure Plus Deadbolt, Secure Plus Latch and Secure Link WiFi Hub. Supported: Secure Pro Zeno Series, Secure Pro Deadbolt (2025), Secure Pro Latch (2025), Vision Zeno Series, Vision Elite, Model 7S, Model 6S, Flex Touch, Access Touch and Secure Link with Matter Support.">
  </picture>
  </a>
</div></center>

[View all supported models and firmware requirements](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/supported-models.md)

## Features

### Lock

Control multiple locks from one dashboard and check their battery levels.

With a door contact sensor, you can set **Home Assistant auto-lock** to lock the door shortly after it closes.

<center><div align="center">
  <picture>
    <source media="(prefers-color-scheme:dark)" srcset="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/01-dashboard-github-dark.svg 1e0x">
    <source media="(prefers-color-scheme:light)" srcset="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/01-dashboard-github-light.svg 1e0x">
    <source media="(prefers-color-scheme:dark)" srcset="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/01-dashboard-marketplace-dark.svg">
    <img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/01-dashboard-marketplace-light.svg" alt="A lock in Home Assistant, with its unlock button, battery level and last operator">
  </picture>
</div></center>

### Dispatch

#### Automations

Turn on the hallway lights when Alex unlocks the front door with a PIN. **Lockly Dispatch Automation** lets you choose which door, person or method triggers your automation.

<center><div align="center">
  <picture>
    <source media="(prefers-color-scheme:dark)" srcset="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/02-automation-dark.svg">
    <img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/02-automation-light.svg" alt="Animation of an automation in Home Assistant: when Alex unlocks the Front Door by PIN pad, turn on the hallway lights">
  </picture>
</div></center>

#### Phone notifications

Get alerts like “Alex unlocked by PIN pad” in the Home Assistant app. Choose which alerts each phone gets and whether they arrive only while you’re away. No automation is required.

<center><div align="center">
  <picture>
    <source media="(prefers-color-scheme:dark)" srcset="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/03-notification-dark.svg">
    <img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/03-notification-light.svg" alt="Animation of a phone's notification settings in Home Assistant, then the notification: Front Door, Alex unlocked by PIN pad">
  </picture>
</div></center>

### Logbook

View the history of several locks on one **Activity** card. See when and how each door was unlocked. Import names from Lockly or add your own.

<center><div align="center">
  <picture>
    <source media="(prefers-color-scheme:dark)" srcset="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/04-activity-github-dark.svg 1e0x">
    <source media="(prefers-color-scheme:light)" srcset="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/04-activity-github-light.svg 1e0x">
    <source media="(prefers-color-scheme:dark)" srcset="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/04-activity-marketplace-dark.svg">
    <img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/04-activity-marketplace-light.svg" alt="Activity card in Home Assistant: Alex unlocked by PIN pad, then Auto locked by Home Assistant, each with its time">
  </picture>
</div></center>

## Installation

[![Open Lockly GATTspeed in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=frozenmartini&repository=Lockly-GATTspeed&category=integration)

Install **Lockly GATTspeed** from the Marketplace, restart Home Assistant and follow the [setup guide](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/install-and-setup.md).

## Requirements

- A supported Lockly lock
- Home Assistant 2026.11 or later with Bluetooth enabled
- A Bluetooth adapter or ESPHome Bluetooth proxy within range of the lock (ESPHome 2026.10.0 or later recommended for a proxy)
- A Lockly **Admin** or **Sub Admin** account with access to the lock’s master code

Dispatch and Logbook need updates from the door. [Check requirements and limitations](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/troubleshooting-and-limits.md).

**Anyone who can use your Home Assistant can unlock your door.** Review [security and privacy](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/security-and-privacy.md) before sharing access.

## Documentation

**[Read the user guide](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/user-guide.md)**

## Credits

Independently implemented from a study of the Lockly Android apps. The integration carries the
Lockly app's own cloud sign-in constants (`cloud_keys.py`), which the app ships to every phone.
Cloud Notifications' connection to Google's push service is adapted from
[firebase-messaging](https://github.com/sdb9696/firebase-messaging) by sdb9696 (MIT License).

Not affiliated with or endorsed by Lockly.

## License

The code and the user guide's text are under the [MIT License](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/LICENSE). This README, its Marketplace version and every
image in the repository are not: they may be displayed and copied for normal use, installation, development and contribution
to this project, but not reused as the documentation or branding of another project. See [NOTICE.md](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/NOTICE.md).

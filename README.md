<p align="center">
<img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/project/banner-mark.png" width="150" alt="Lockly GATTspeed">
</p>

<h1 align="center">Lockly GATTspeed</h1>

<p align="center">
  <a href="https://analytics.home-assistant.io/"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fanalytics.home-assistant.io%2Fcustom_integrations.json&amp;query=%24.lockly_gattspeed.total&amp;label=installs&amp;logo=home-assistant&amp;color=41BDF5" alt="Installs"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.11%2B-41BDF5" alt="Home Assistant 2026.11 or later">
  <img src="https://img.shields.io/badge/source%20code-MIT-green" alt="Source code: MIT">
</p>

Lockly GATTspeed is a Home Assistant integration that lets you lock and unlock your Lockly lock **directly over Bluetooth**, even when your internet is down. GATTspeed uses Lockly's servers only to sign in, get your lock's codes and people's names, and receive optional Cloud Notifications. On older-command locks, the names are the labels for PINs, fingerprints, eBadges and cards in the Lockly app.

Keep your Lockly app for firmware updates and Lockly's own features. If you have a hub, keep it too so you can still use the app away from home.

<!-- PICTURE: A diagram showing the Bluetooth connection from Home Assistant to the lock, alongside the Lockly app's connection through its hub. -->

## Will it work with my lock?

Look up your lock by name in the [model list](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/supported-models.md) and check the firmware listed for your model code.

- The **Visage Zeno Series** works with GATTspeed.
- The **Secure Plus Deadbolt** works with GATTspeed, optionally with a Secure Link WiFi Hub or Secure Link with Matter Support.

The model list shows each model's status (verified, supported or unsupported).

<details>
<summary>Show the supported locks and hubs</summary>

<table>
<tr><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/01a-visage-zeno.png" width="120" alt="Visage Zeno Series"><br>Visage Zeno Series</td><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/08-secure-pro-zeno.png" width="120" alt="Secure Pro Zeno Series"><br>Secure Pro Zeno Series</td><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/07-pin-genie-pro-zeno.png" width="120" alt="PIN Genie Pro Zeno Series"><br>PIN Genie Pro Zeno Series</td></tr>
<tr><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/04-secure-pro-deadbolt-2025.png" width="120" alt="Secure Pro Deadbolt (2025)"><br>Secure Pro Deadbolt (2025)</td><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/05-secure-pro-latch-2025.png" width="120" alt="Secure Pro Latch (2025)"><br>Secure Pro Latch (2025)</td><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/01b-vision-zeno.png" width="120" alt="Vision Zeno Series"><br>Vision Zeno Series</td></tr>
<tr><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/02-secure-plus-deadbolt.png" width="120" alt="Secure Plus Deadbolt"><br>Secure Plus Deadbolt</td><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/03-secure-plus-latch.png" width="120" alt="Secure Plus Latch"><br>Secure Plus Latch</td><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/06-vision-elite.png" width="120" alt="Vision Elite"><br>Vision Elite</td></tr>
<tr><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/11-model-7s.png" width="120" alt="Model 7S"><br>Model 7S</td><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/10-model-6s.png" width="120" alt="Model 6S"><br>Model 6S</td><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/09-touch-pgd7y.png" width="120" alt="Flex Touch"><br>Flex Touch</td></tr>
<tr><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/12-touch-pgd7a.png" width="120" alt="Access Touch"><br>Access Touch</td><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/13a-secure-link-hub.png" width="120" alt="Secure Link WiFi Hub"><br>Secure Link WiFi Hub</td><td align="center" width="33%"><img src="https://raw.githubusercontent.com/frozenmartini/Lockly-GATTspeed/main/protected-assets/drawings/13b-matter-link-hub.png" width="120" alt="Secure Link with Matter Support"><br>Secure Link with Matter Support</td></tr>
</table>

</details>

## What you get in Home Assistant

Use the lock entity to lock or unlock the door and see the bolt's state. The other entities show the battery level, whether GATTspeed is connected and which Bluetooth radio carried the last command. The **Report Log** switch records a file you can send with a problem report.

A feed tells Home Assistant about a change it didn’t make. On older-command locks, updates come from the lock’s Bluetooth broadcast. On newer-command locks, a door sensor or an Apple Home broadcast can prompt GATTspeed to read the lock. If your lock has its own Wi-Fi, you can also turn on **Receive cloud updates** under **Cloud feed** to receive notifications from the **Lockly Cloud Notification Server**.

With a feed, you can use **Lockly Dispatch Automation** to run an automation when someone locks or unlocks. Choose the lock and, if you like, a name or a method such as **PIN pad**.

The Logbook records lock activity, like the **Log** tab in the Lockly app. You can import names from Lockly or choose your own in Home Assistant. Automations using Dispatch keep working with the Logbook off.

In the lock's settings, you can choose a door contact, a separate sensor on your door, and set how long the Home Assistant auto-lock waits after the door shuts.

## Install and set up

1. Open the **Marketplace** in Home Assistant and search for **Lockly GATTspeed** under **Browse**. Open the listing, select **Install** and restart Home Assistant. To install by hand, copy `custom_components/lockly_gattspeed/` into the `custom_components/` folder in your Home Assistant configuration folder, then restart Home Assistant.
2. Close the Lockly app on nearby phones. In **Settings → Devices & services**, select **Add** for the discovered lock, or select **Add integration → Lockly GATTspeed** and choose your lock.
3. Sign in with the Lockly account that owns the lock. Choose your home and lock if asked. GATTspeed connects over Bluetooth, tests the codes, reads the lock's status and checks its model before adding it. The setup guide walks you through each screen.

## Before you rely on it

You need Home Assistant 2026.11 or later, with the **Bluetooth** integration working and a Bluetooth adapter or an ESPHome Bluetooth proxy within range of the lock. The lock accepts one Bluetooth connection at a time. GATTspeed connects when it needs the lock and lets go again so the Lockly app can use it.

Anyone who can use your Home Assistant can unlock your door. The security guide explains what Home Assistant keeps. If you use a Secure Link WiFi Hub or Secure Link with Matter Support or have a lock paired to an Apple Home hub, see *Troubleshooting and limits* in the user guide.

## User guide

- [Start here](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/user-guide.md) to check what you need.
- [Supported models](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/supported-models.md) lists each model's status, model codes and firmware limits.
- [Install and set up](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/install-and-setup.md) explains how to add or remove a lock.
- [How it works](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/how-it-works.md) explains how GATTspeed connects and hears about changes at the door.
- [Using the lock](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/using-the-lock.md) explains the lock's states, entities and messages.
- [The lock's settings](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/settings.md) covers the door contact, timers, Apple Home and notifications.
- [Automations and several locks](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/automations.md) shows how to set up **Lockly Dispatch Automation**, check who last used a lock and choose one lock among several.
- [Security and privacy](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/security-and-privacy.md) explains how GATTspeed protects commands and what it sends to Lockly.
- [Troubleshooting and limits](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/docs/troubleshooting-and-limits.md) explains notices, how to report a problem and the limits.

## How it was made

Independently implemented from a study of the Lockly Android apps. The integration carries the
Lockly app's own cloud sign-in constants (`cloud_keys.py`), which the app ships to every phone.
Cloud Notifications' connection to Google's push service is adapted from
[firebase-messaging](https://github.com/sdb9696/firebase-messaging) by sdb9696 (MIT License).

Not affiliated with or endorsed by Lockly.

## License

The code and the user guide's text are under the [MIT License](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/LICENSE). This README, its Marketplace version and every
image in the repository are not: they may be displayed and copied for normal use, installation, development and contribution
to this project, but not reused as the documentation or branding of another project. See [NOTICE.md](https://github.com/frozenmartini/Lockly-GATTspeed/blob/main/NOTICE.md).

# Lockly GATTspeed user guide

<!-- toc -->
**User guide**

<details open>
<summary><b>Getting started</b> (this page)</summary>

*What Lockly GATTspeed is, what you need and which locks work with it.*

- [What it is](#what-it-is)
- [What you need](#what-you-need)
  - [Home Assistant and Bluetooth](#home-assistant-and-bluetooth)
  - [A Lockly account with access to the lock](#a-lockly-account-with-access-to-the-lock)
  - [A supported lock](#a-supported-lock)
  - [Model status](#model-status)

</details>

<details>
<summary><b>Install and set up</b></summary>

- **[Go to Install and set up](install-and-setup.md):** installing GATTspeed, adding a lock and removing one.
- [Install](install-and-setup.md#install)
- [Add the lock](install-and-setup.md#add-the-lock)
- [If setup stops](install-and-setup.md#if-setup-stops)
- [What Home Assistant keeps](install-and-setup.md#what-home-assistant-keeps)
- [Removing a lock](install-and-setup.md#removing-a-lock)
  - [What removal deletes](install-and-setup.md#what-removal-deletes)
  - [What removal leaves](install-and-setup.md#what-removal-leaves)
  - [Adding it again](install-and-setup.md#adding-it-again)

</details>

<details>
<summary><b>How it works</b></summary>

- **[Go to How it works](how-it-works.md):** how GATTspeed uses the lock's single Bluetooth connection, how it chooses a radio, how the two lock families differ and how Home Assistant hears about changes it didn't make.
- [How your lock works with Home Assistant](how-it-works.md#how-your-lock-works-with-home-assistant)
  - [One connection at a time](how-it-works.md#one-connection-at-a-time)
  - [When GATTspeed connects](how-it-works.md#when-gattspeed-connects)
  - [How long it stays connected](how-it-works.md#how-long-it-stays-connected)
  - [Radios: which one carries the connection](how-it-works.md#radios-which-one-carries-the-connection)
  - [Newer-command locks](how-it-works.md#newer-command-locks)
  - [Older-command locks](how-it-works.md#older-command-locks)
- [How Home Assistant hears changes (the feeds)](how-it-works.md#how-home-assistant-hears-changes-the-feeds)
  - [Door sensor](how-it-works.md#door-sensor)
  - [Apple Home broadcast](how-it-works.md#apple-home-broadcast)
  - [Cloud Notifications](how-it-works.md#cloud-notifications)
  - [Bluetooth broadcast](how-it-works.md#bluetooth-broadcast)
  - [How long it takes](how-it-works.md#how-long-it-takes)

</details>

<details>
<summary><b>Using the lock</b></summary>

- **[Go to Using the lock](using-the-lock.md):** locking and unlocking the door, what the lock entity and other entities show, when GATTspeed retries a command and what the messages and Jammed state mean.
- [Lock and unlock](using-the-lock.md#lock-and-unlock)
- [What the lock entity shows](using-the-lock.md#what-the-lock-entity-shows)
- [How long a command takes](using-the-lock.md#how-long-a-command-takes)
  - [How soon the event and the Logbook entry follow](using-the-lock.md#how-soon-the-event-and-the-logbook-entry-follow)
- [When a lock does not succeed](using-the-lock.md#when-a-lock-does-not-succeed)
- [When an unlock does not succeed](using-the-lock.md#when-an-unlock-does-not-succeed)
- [Older-command locks: a refused one-time value](using-the-lock.md#older-command-locks-a-refused-one-time-value)
- [Messages](using-the-lock.md#messages)
- [Jammed](using-the-lock.md#jammed)
- [Entities](using-the-lock.md#entities)
  - [The list](using-the-lock.md#the-list)
  - [The lock](using-the-lock.md#the-lock)
  - [Link](using-the-lock.md#link)
  - [Battery](using-the-lock.md#battery)
  - [Radio](using-the-lock.md#radio)
  - [Report Log](using-the-lock.md#report-log)
  - [The Logbook sensor](using-the-lock.md#the-logbook-sensor)
  - [Show the Logbook on a dashboard](using-the-lock.md#show-the-logbook-on-a-dashboard)
  - [When an entity is unavailable](using-the-lock.md#when-an-entity-is-unavailable)
  - [The device page](using-the-lock.md#the-device-page)

</details>

<details>
<summary><b>The lock's settings</b></summary>

- **[Go to The lock's settings](settings.md):** choosing a door sensor, the Home Assistant auto-lock delay, your Apple Home pairing, cloud updates, phone notifications, account settings, and the Logbook and its names.
- [Opening the settings](settings.md#opening-the-settings)
- [Door contact sensor](settings.md#door-contact-sensor)
- [Auto-lock (the Home Assistant auto-lock)](settings.md#auto-lock-the-home-assistant-auto-lock)
- [The hardware auto-lock](settings.md#the-hardware-auto-lock)
- [Apple Home](settings.md#apple-home)
- [Cloud Notifications](settings.md#cloud-notifications)
- [Phone notifications: the Paddock](settings.md#phone-notifications-the-paddock)
  - [Adding the Paddock](settings.md#adding-the-paddock)
  - [Adding a phone](settings.md#adding-a-phone)
  - [What the notification says, and when](settings.md#what-the-notification-says-and-when)
- [Account settings](settings.md#account-settings)
- [Logbook](settings.md#logbook)
  - [Deleting a Lock or Logbook subentry](settings.md#deleting-a-lock-or-logbook-subentry)
  - [Turn the Logbook on or off](settings.md#turn-the-logbook-on-or-off)
  - [Read names from your Lockly account](settings.md#read-names-from-your-lockly-account)
  - [Read the import result](settings.md#read-the-import-result)
  - [Type your own name for a person or credential](settings.md#type-your-own-name-for-a-person-or-credential)
  - [When an import replaces a name you entered](settings.md#when-an-import-replaces-a-name-you-entered)
  - [Where you'll see a new name](settings.md#where-youll-see-a-new-name)

</details>

<details>
<summary><b>Automations and several locks</b></summary>

- **[Go to Automations and several locks](automations.md):** using **Lockly Dispatch Automation**, checking who last used a lock, choosing one lock among several, the Logbook sensor and the event fields.
- [Choosing when the automation runs](automations.md#choosing-when-the-automation-runs)
- [Checking who last used the lock](automations.md#checking-who-last-used-the-lock)
  - [When the phone condition applies](automations.md#when-the-phone-condition-applies)
- [The event `lockly_gattspeed_event`](automations.md#the-event-lockly_gattspeed_event)
- [How the Logbook sensor differs from the event](automations.md#how-the-logbook-sensor-differs-from-the-event)
- [Examples](automations.md#examples)
  - [Example: who unlocked the door](automations.md#example-who-unlocked-the-door)
  - [Example: door left unlocked](automations.md#example-door-left-unlocked)
- [Several locks](automations.md#several-locks)
  - [One Lockly account](automations.md#one-lockly-account)
  - [One Lockly home per Home Assistant](automations.md#one-lockly-home-per-home-assistant)
  - [Cloud Notifications](automations.md#cloud-notifications)
  - [Radios](automations.md#radios)
  - [Locks with the same name](automations.md#locks-with-the-same-name)
  - [Automations for one lock among several](automations.md#automations-for-one-lock-among-several)
  - [Removing one lock](automations.md#removing-one-lock)

</details>

<details>
<summary><b>Security and privacy</b></summary>

- **[Go to Security and privacy](security-and-privacy.md):** how GATTspeed protects commands, what Home Assistant stores and what GATTspeed sends to Lockly.
- [How the lock's messages are protected](security-and-privacy.md#how-the-locks-messages-are-protected)
- [What Home Assistant stores](security-and-privacy.md#what-home-assistant-stores)
- [What is sent to Lockly, and when](security-and-privacy.md#what-is-sent-to-lockly-and-when)
- [How Lockly GATTspeed talks to Lockly](security-and-privacy.md#how-lockly-gattspeed-talks-to-lockly)
- [Diagnostics and the Report Log](security-and-privacy.md#diagnostics-and-the-report-log)

</details>

<details>
<summary><b>Troubleshooting and limits</b></summary>

- **[Go to Troubleshooting and limits](troubleshooting-and-limits.md):** what to do when you see a notice, how to sign in again, how to report a problem and the limits.
- [Notices and troubleshooting](troubleshooting-and-limits.md#notices-and-troubleshooting)
  - [Every notice, and what to do](troubleshooting-and-limits.md#every-notice-and-what-to-do)
  - [Signing in again (re-authentication)](troubleshooting-and-limits.md#signing-in-again-re-authentication)
  - [When Lockly refuses the saved sign-in](troubleshooting-and-limits.md#when-lockly-refuses-the-saved-sign-in)
  - [The fix for "notification settings need a change"](troubleshooting-and-limits.md#the-fix-for-notification-settings-need-a-change)
  - [The fix for "no notifications from the Lockly Cloud Notification Server"](troubleshooting-and-limits.md#the-fix-for-no-notifications-from-the-lockly-cloud-notification-server)
  - [Cannot connect](troubleshooting-and-limits.md#cannot-connect)
  - [When the Lockly app, Apple Home or a hub has the lock](troubleshooting-and-limits.md#when-the-lockly-app-apple-home-or-a-hub-has-the-lock)
  - [Command errors](troubleshooting-and-limits.md#command-errors)
  - [No notifications, or no name on an event](troubleshooting-and-limits.md#no-notifications-or-no-name-on-an-event)
  - [Other warnings in Home Assistant's log](troubleshooting-and-limits.md#other-warnings-in-home-assistants-log)
- [Reporting a problem](troubleshooting-and-limits.md#reporting-a-problem)
  - [Send two things](troubleshooting-and-limits.md#send-two-things)
  - [Record a Report Log](troubleshooting-and-limits.md#record-a-report-log)
  - [What is hidden and what is not](troubleshooting-and-limits.md#what-is-hidden-and-what-is-not)
  - [Download diagnostics](troubleshooting-and-limits.md#download-diagnostics)
  - [What to put in the issue](troubleshooting-and-limits.md#what-to-put-in-the-issue)
- [Known limits](troubleshooting-and-limits.md#known-limits)
  - [Hubs, camera locks and Apple Home](troubleshooting-and-limits.md#hubs-camera-locks-and-apple-home)
  - [Only one connection at a time](troubleshooting-and-limits.md#only-one-connection-at-a-time)
  - [When a change reaches Home Assistant](troubleshooting-and-limits.md#when-a-change-reaches-home-assistant)
  - [Cloud Notifications](troubleshooting-and-limits.md#cloud-notifications)
  - [Setup, radios and Home Assistant](troubleshooting-and-limits.md#setup-radios-and-home-assistant)
  - [After a Home Assistant restart](troubleshooting-and-limits.md#after-a-home-assistant-restart)
  - [Security](troubleshooting-and-limits.md#security)

</details>

<details>
<summary><b>Supported models</b></summary>

- **[Go to Supported models](supported-models.md):** every supported model with its status (verified, supported or unsupported).
- [Find your lock by name](supported-models.md#find-your-lock-by-name)
- [Newer-command locks](supported-models.md#newer-command-locks)
  - [Lockly Visage Zeno Series](supported-models.md#lockly-visage-zeno-series)
  - [Lockly Secure Pro Zeno Series](supported-models.md#lockly-secure-pro-zeno-series)
  - [Lockly PIN Genie Pro Zeno Series](supported-models.md#lockly-pin-genie-pro-zeno-series)
  - [Lockly Secure Pro Deadbolt (2025)](supported-models.md#lockly-secure-pro-deadbolt-2025)
  - [Lockly Secure Pro Latch (2025)](supported-models.md#lockly-secure-pro-latch-2025)
  - [Lockly Vision Zeno Series](supported-models.md#lockly-vision-zeno-series)
- [Older-command locks](supported-models.md#older-command-locks)
  - [Lockly Secure Plus Deadbolt](supported-models.md#lockly-secure-plus-deadbolt)
  - [Lockly Secure Plus Latch](supported-models.md#lockly-secure-plus-latch)
  - [Lockly Vision Elite](supported-models.md#lockly-vision-elite)
  - [Lockly Model 7S](supported-models.md#lockly-model-7s)
  - [Lockly Model 6S](supported-models.md#lockly-model-6s)
- [Touch locks](supported-models.md#touch-locks)
  - [Lockly Flex Touch](supported-models.md#lockly-flex-touch)
  - [Lockly Access Touch](supported-models.md#lockly-access-touch)
- [If you have a Lockly hub](supported-models.md#if-you-have-a-lockly-hub)
  - [Lockly Secure Link WiFi Hub](supported-models.md#lockly-secure-link-wifi-hub)
  - [Lockly Secure Link with Matter Support](supported-models.md#lockly-secure-link-with-matter-support)

</details>
<!-- /toc -->

## What it is

Lockly GATTspeed is a Home Assistant integration that lets you lock and unlock your Lockly smart lock **directly over Bluetooth**. GATTspeed sends the command from Home Assistant to your lock without going through Lockly's servers, so you can still lock and unlock the door when your internet is down.

GATTspeed uses your Lockly account in only a few situations.

- When you add a lock, you sign in so GATTspeed can get the lock's codes and the names it shows for who used the lock: the people on a newer-command lock, or the labels of the PINs, fingerprints, eBadges and cards on an older-command lock.
- To update the names for your account, open the [**Logbook** gear](settings.md#logbook), turn on **Import names from Lockly** and press **Submit**. This imports names once. You can also type names without signing in.
- If the lock stops accepting its codes, GATTspeed gets them again. This can happen after you change the lock's master code.
- If your lock has its own Wi-Fi, you can turn on **Receive cloud updates** under [**Cloud feed**](settings.md#cloud-notifications). It’s off by default. The [lock family table](#a-supported-lock) shows which locks support Cloud Notifications. [How Home Assistant hears changes](how-it-works.md#how-home-assistant-hears-changes-the-feeds) explains how they work.

GATTspeed never uses your account to lock or unlock the door. Once you've added the lock, GATTspeed doesn't sign in to Lockly again when Home Assistant starts or reloads. If Cloud Notifications are on, GATTspeed does reopen the listen-only connection to Lockly's MQTT server each time Home Assistant starts. [Security and privacy](security-and-privacy.md) explains how GATTspeed communicates with Lockly.

Lockly does not make, approve or support GATTspeed.

Your lock accepts **one Bluetooth connection at a time**. GATTspeed connects when it needs the lock and lets go again so the Lockly app or Apple Home can use it too. [How your lock works with Home Assistant](how-it-works.md#how-your-lock-works-with-home-assistant) explains how they share the connection and what to expect when you use the Lockly app.

## What you need

### Home Assistant and Bluetooth

You need **Home Assistant 2026.11 or later**.

Home Assistant also needs a Bluetooth radio within range of your lock. You can use the Home Assistant machine's own Bluetooth adapter, a USB Bluetooth adapter or an [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html) placed near the lock. If you use a USB adapter with a container or Docker installation, you need to pass the adapter through to Home Assistant.

GATTspeed chooses a radio that can reach the lock without any setup on your part. If several radios hear the lock, GATTspeed tries up to three at once, starting with the ones that connected fastest before. See [how GATTspeed chooses a radio](how-it-works.md#radios-which-one-carries-the-connection).

**For a proxy, we recommend ESPHome 2026.10.0 or later.** It stops trying to connect as soon as GATTspeed tells it to stop. An older proxy still works, but it can stay busy after GATTspeed gives up on a connection, until the attempt times out on the proxy.

<a name="a-lockly-account-that-owns-the-lock"></a>

### A Lockly account with access to the lock

You can sign in as an **Admin** or **Sub Admin** with the email address and password you use in the Lockly app. GATTspeed needs the lock’s master code during setup. If you’re a **Sub Admin**, you’ll see the lock only if your account has that code.

### A supported lock

Lockly locks fall into two families, **newer-command locks** and **older-command locks**. Your lock's family determines how GATTspeed sends it a command and which other features are available.

| Feature | Newer-command locks | Older-command locks |
|---|---|---|
| **Models** | The models in this family are the Visage Zeno Series, Secure Pro Zeno Series, PIN Genie Pro Zeno Series, Vision Zeno Series, Secure Pro Deadbolt (2025) and Secure Pro Latch (2025). | The models in this family are the Secure Plus Deadbolt and Latch codes in the [model list](supported-models.md), Model 7S, Model 6S, Access Touch (also sold as Flex Touch Pro Retrofit), Flex Touch, Access Touch Pro and Vision Elite. |
| **Wi-Fi of its own** | The Visage Zeno, Secure Pro Zeno, PIN Genie Pro Zeno and both 2025 Secure Pro models have their own Wi-Fi. The Vision Zeno is a camera lock with its own camera hub. | These locks have no Wi-Fi of their own. The model list shows which ones can use a Secure Link WiFi Hub or Secure Link with Matter Support for Wi-Fi. |
| **Cloud Notifications** | GATTspeed offers Cloud Notifications when your Lockly account shows that the lock's Wi-Fi is set up. They are optional. | GATTspeed never offers Cloud Notifications for these locks. It hears changes through the lock's own Bluetooth broadcast. |
| **Apple Home** | Only the Visage Zeno, Secure Pro Zeno, PIN Genie Pro Zeno and Vision Zeno support Apple Home. | These locks do not support Apple Home. |
| **Who the lock names in its log** | The lock identifies people by name from your Lockly account. | The lock identifies the PIN, fingerprint, eBadge or card by the label you gave it in the Lockly app. |
| **Before a command** | GATTspeed can send the command without an extra step. | Except on the Vision Elite, GATTspeed first reads the lock's status once per connection to get a one-time value that each command needs. |
| **Firmware** | GATTspeed supports any firmware version. | Most models require a minimum firmware version, and one latch also has a maximum. The model list gives the limits for each model. If your lock's firmware falls outside its range, GATTspeed refuses the lock during setup. |
| **Hub** | These locks use no Secure Link WiFi Hub or Secure Link with Matter Support. | A Secure Link WiFi Hub or Secure Link with Matter Support is optional for every lock in this family except the Vision Elite, which has its own camera hub. |

[How your lock works with Home Assistant](how-it-works.md#how-your-lock-works-with-home-assistant) explains how GATTspeed works with each family. To learn how Home Assistant hears about a change the lock made on its own, see [How Home Assistant hears changes](how-it-works.md#how-home-assistant-hears-changes-the-feeds).

### Model status

You can look up every supported model code, its supported firmware and its status (verified, supported or unsupported) in the model list, [Which Lockly locks work with Lockly GATTspeed](supported-models.md).

The model list gives each model's status. If a model in the list fails, that's a bug, so please report it. The most useful thing you can send is a diagnostics download or a Report Log attached to an issue. [Reporting a problem](troubleshooting-and-limits.md#reporting-a-problem) explains how. GATTspeed can send only the commands on its fixed list, as [Security and privacy](security-and-privacy.md) explains.

- The **Secure Link WiFi Hub and Secure Link with Matter Support** (`PGH200`, `PGH220`, `PGH230`, `PGH260`) work alongside GATTspeed. GATTspeed never communicates with a hub or uses the hub's own notifications.

GATTspeed supports only the locks in the model list. A lock never appears in the list of locks you can add unless its Bluetooth name starts with `PGK`, `PGD` or `LOCKLY` followed by a series code. If the lock appears but GATTspeed doesn't recognize its type, setup stops. [If setup stops](install-and-setup.md#if-setup-stops) explains what you'll see.

**Keep your Lockly app:** firmware updates and Lockly's own features come through it. If you have a hub, keep it too: the Lockly app uses it to reach the lock when you are away from home.

<!-- nav -->

---

Next: [Install and set up](install-and-setup.md)
<!-- /nav -->

# Which Lockly locks work with Lockly GATTspeed

<!-- toc -->
**User guide**

<details>
<summary><b>Getting started</b></summary>

- **[Go to Getting started](user-guide.md):** what Lockly GATTspeed is, what you need and which locks work with it.
- [What it is](user-guide.md#what-it-is)
- [What you need](user-guide.md#what-you-need)
  - [Home Assistant and Bluetooth](user-guide.md#home-assistant-and-bluetooth)
  - [A Lockly account with access to the lock](user-guide.md#a-lockly-account-with-access-to-the-lock)
  - [A supported lock](user-guide.md#a-supported-lock)
  - [Model status](user-guide.md#model-status)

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

<details open>
<summary><b>Supported models</b> (this page)</summary>

*Every supported model with its status (verified, supported or unsupported).*

- [Find your lock by name](#find-your-lock-by-name)
- [Newer-command locks](#newer-command-locks)
  - [Lockly Visage Zeno Series](#lockly-visage-zeno-series)
  - [Lockly Secure Pro Zeno Series](#lockly-secure-pro-zeno-series)
  - [Lockly PIN Genie Pro Zeno Series](#lockly-pin-genie-pro-zeno-series)
  - [Lockly Secure Pro Deadbolt (2025)](#lockly-secure-pro-deadbolt-2025)
  - [Lockly Secure Pro Latch (2025)](#lockly-secure-pro-latch-2025)
  - [Lockly Vision Zeno Series](#lockly-vision-zeno-series)
- [Older-command locks](#older-command-locks)
  - [Lockly Secure Plus Deadbolt](#lockly-secure-plus-deadbolt)
  - [Lockly Secure Plus Latch](#lockly-secure-plus-latch)
  - [Lockly Vision Elite](#lockly-vision-elite)
  - [Lockly Model 7S](#lockly-model-7s)
  - [Lockly Model 6S](#lockly-model-6s)
- [Touch locks](#touch-locks)
  - [Lockly Flex Touch](#lockly-flex-touch)
  - [Lockly Access Touch](#lockly-access-touch)
- [If you have a Lockly hub](#if-you-have-a-lockly-hub)
  - [Lockly Secure Link WiFi Hub](#lockly-secure-link-wifi-hub)
  - [Lockly Secure Link with Matter Support](#lockly-secure-link-with-matter-support)

</details>
<!-- /toc -->

Lockly GATTspeed is a Home Assistant integration that lets you lock and unlock your door
**directly over Bluetooth**, even when your internet is down. It uses Home Assistant's Bluetooth
adapter or an ESPHome Bluetooth proxy near the door that extends Home Assistant's Bluetooth reach.
Keep your Lockly app: firmware updates and Lockly's own features come through it. If you have a hub,
keep it too: the Lockly app uses it to reach the lock when you are away from home.

## Find your lock by name

Look for the name on your box or in the Lockly app, such as *Visage Zeno Series*, and find it in the
list below. Each model's **Status** shows whether it is verified or supported:

- **Verified** — GATTspeed has been confirmed working on this model.
- **Supported** — GATTspeed is built for this model and set-up, locking and unlocking should work.

After you add the lock, the diagnostics download in Home Assistant shows the model code your lock reports.

Some boxes carry a different name from the one in the list.

- **Secure Pro Deadbolt Edition 2.0** is the original Secure Pro. Look under **Secure Plus Deadbolt**.
  The box code starts with `PGD728W` and ends with a colour code, as in `PGD728WSN`.
- **Secure Pro Latch Edition 2.0** is the original Secure Pro Latch. Look under **Secure Plus Latch**.
  Its box code starts with `PGD628W` and ends with a colour code, as in `PGD628WSN`.
- **Secure Pro Deadbolt (2025)** is sold as `PGD728WSNE1` or `PGD728WMBE1`.
  **Secure Pro Latch (2025)** is sold as `PGD628WSNE1` or `PGD628WMBE1`.

On these Secure Pro boxes, `W` stands for Secure Pro and `SN` or `MB` identifies the colour.
The `E1` at the end of the 2025 codes means the lock has built-in Wi-Fi. The original kits
have no `E1`: the lock has no built-in Wi-Fi, and a Secure Link hub is in the box.

GATTspeed supports only the locks listed below. The two families, **newer-command locks** and
**older-command locks**, differ in how GATTspeed sends a command and which features you can use.
GATTspeed supports any firmware version on newer-command locks. For an older-command lock, check the firmware
beside your model code. GATTspeed will stop during setup if your version falls outside that range.

## Newer-command locks

These locks take any firmware version. They have their own Wi-Fi, except the Vision Zeno, which is a
camera lock with its own camera hub.

### Lockly Visage Zeno Series

<img src="../protected-assets/drawings/01a-visage-zeno.png" width="240" alt="Lockly Visage Zeno Series">

| | |
|---|---|
| **Model code** | `PGK728WRHK` |
| **Status** | Verified |
| **Battery reading** | Reads the lithium battery level. |
| **How the Lockly app connects** | The lock has its own Wi-Fi. |

### Lockly Secure Pro Zeno Series

<img src="../protected-assets/drawings/08-secure-pro-zeno.png" width="240" alt="Lockly Secure Pro Zeno Series">

| | |
|---|---|
| **Model code** | `PGK728WHK` |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | The lock has its own Wi-Fi. |

### Lockly PIN Genie Pro Zeno Series

<img src="../protected-assets/drawings/07-pin-genie-pro-zeno.png" width="240" alt="Lockly PIN Genie Pro Zeno Series">

| | |
|---|---|
| **Model code** | `PGK7SWHK` |
| **Status** | Verified |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | The lock has its own Wi-Fi. |

### Lockly Secure Pro Deadbolt (2025)

<img src="../protected-assets/drawings/04-secure-pro-deadbolt-2025.png" width="240" alt="Lockly Secure Pro Deadbolt (2025)">

| | |
|---|---|
| **Model code** | `PGD728FG25` |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | The lock has its own Wi-Fi. |

### Lockly Secure Pro Latch (2025)

<img src="../protected-assets/drawings/05-secure-pro-latch-2025.png" width="240" alt="Lockly Secure Pro Latch (2025)">

| | |
|---|---|
| **Model code** | `PGD628FG25` |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | The lock has its own Wi-Fi. |

### Lockly Vision Zeno Series

<img src="../protected-assets/drawings/01b-vision-zeno.png" width="240" alt="Lockly Vision Zeno Series">

| | |
|---|---|
| **Model code** | `PGK798HK` |
| **Status** | Supported |
| **Battery reading** | Reads the lithium battery level. |
| **How the Lockly app connects** | This camera lock uses its own hub. The hub connects without Bluetooth. |

## Older-command locks

The Vision Elite includes the time in its lock command. The other older-command locks read a one-time
value once per Bluetooth connection and include it in each lock or unlock command. All of them use the
older activity log, which takes a single request to read. Check the firmware beside your model code.

### Lockly Secure Plus Deadbolt

<img src="../protected-assets/drawings/02-secure-plus-deadbolt.png" width="240" alt="Lockly Secure Plus Deadbolt">

| | |
|---|---|
| **Model code** | `PGD728` (firmware 1.09.38 or later)<br>`PGD728F` (firmware 1.01.51 or later)<br>`PGD728FN` (firmware 1.01.51 or later)<br>`PGD728N` (firmware 1.09.38 or later)<br>`PGD728FNP` (firmware 1.01.51 or later)<br>`PGD728FNPU` (firmware 1.00.01 or later)<br>`PGD728FNC` (any firmware version)<br>`PGD728FNG3` (any firmware version) |
| **Status** | Verified |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | A Secure Link WiFi Hub or Secure Link with Matter Support lets you use the app away from home. Without one, the app uses Bluetooth only. |

### Lockly Secure Plus Latch

<img src="../protected-assets/drawings/03-secure-plus-latch.png" width="240" alt="Lockly Secure Plus Latch">

| | |
|---|---|
| **Model code** | `PGD628F` (firmware 4.03.01 or later, below 8.00.00)<br>`PGD628` (firmware 1.00.92 or later)<br>`PGD628A` (firmware 1.00.92 or later)<br>`PGD628FN` (firmware 0.00.14 or later)<br>`PGD628FC` (firmware 0.00.21 or later)<br>`PGD628FNC` (any firmware version) |
| **Status** | Verified |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | A Secure Link WiFi Hub or Secure Link with Matter Support lets you use the app away from home. Without one, the app uses Bluetooth only. |

### Lockly Vision Elite

<img src="../protected-assets/drawings/06-vision-elite.png" width="240" alt="Lockly Vision Elite">

| | |
|---|---|
| **Model code** | `PGD798NV` (any firmware version) |
| **Status** | Supported |
| **Battery reading** | Reads the lithium battery level. |
| **How the Lockly app connects** | This camera lock uses its own hub. The hub connects without Bluetooth. |

### Lockly Model 7S

<img src="../protected-assets/drawings/11-model-7s.png" width="240" alt="Lockly Model 7S">

| | |
|---|---|
| **Model code** | `PGD7S` (firmware 1.09.38 or later) |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | A Secure Link WiFi Hub or Secure Link with Matter Support lets you use the app away from home. Without one, the app uses Bluetooth only. |

### Lockly Model 6S

<img src="../protected-assets/drawings/10-model-6s.png" width="240" alt="Lockly Model 6S">

| | |
|---|---|
| **Model code** | `PGD6S` (firmware 1.00.92 or later) |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | A Secure Link WiFi Hub or Secure Link with Matter Support lets you use the app away from home. Without one, the app uses Bluetooth only. |

## Touch locks

The Touch locks are older-command locks too. Find your model number under the drawing that looks
like your lock. The second row is the same lock sold with a Secure Link hub and a wired door sensor
in the box.

### Lockly Flex Touch

<img src="../protected-assets/drawings/09-touch-pgd7y.png" width="240" alt="Lockly Flex Touch">

| | |
|---|---|
| **Lock only** | `PGD7Y`: Flex Touch, Model X |
| **With a Secure Link hub and a wired door sensor in the box** | `PGD7YW`: Access Touch Pro |
| **Firmware** | Any firmware version |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | A Secure Link WiFi Hub or Secure Link with Matter Support lets you use the app away from home. Without one, the app uses Bluetooth only. |

### Lockly Access Touch

<img src="../protected-assets/drawings/12-touch-pgd7a.png" width="240" alt="Lockly Access Touch">

| | |
|---|---|
| **Lock only** | `PGD7A`: Access Touch, Access Touch Retrofit |
| **With a Secure Link hub and a wired door sensor in the box** | `PGD7AW`: Flex Touch Pro, Flex Touch Pro Retrofit |
| **Firmware** | Any firmware version |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | A Secure Link WiFi Hub or Secure Link with Matter Support lets you use the app away from home. Without one, the app uses Bluetooth only. |

## If you have a Lockly hub

An older-command lock can use a Lockly hub, except the Vision Elite, which comes with its own camera hub.

### Lockly Secure Link WiFi Hub

<img src="../protected-assets/drawings/13a-secure-link-hub.png" width="240" alt="Lockly Secure Link WiFi Hub">

| | |
|---|---|
| **Model code** | `PGH200` · `PGH220` · `PGH230` |
| **Status** | Verified |

### Lockly Secure Link with Matter Support

<img src="../protected-assets/drawings/13b-matter-link-hub.png" width="240" alt="Lockly Secure Link with Matter Support">

| | |
|---|---|
| **Model code** | `PGH260` |
| **Status** | Supported |

You can leave the lock paired to either hub in the Lockly app. Both hubs carry the Secure Link name,
so check the model code on the hub.
GATTspeed sets up, locks and unlocks the lock directly over Bluetooth. It hears changes through
the lock's Bluetooth broadcast. The hub keeps working with the Lockly app. GATTspeed never
communicates with the hub or uses its notifications.

<!-- nav -->

---

[Back to the start of the guide](user-guide.md)
<!-- /nav -->

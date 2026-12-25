# Security and privacy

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

<details open>
<summary><b>Security and privacy</b> (this page)</summary>

*How GATTspeed protects commands, what Home Assistant stores and what GATTspeed sends to Lockly.*

- [How the lock's messages are protected](#how-the-locks-messages-are-protected)
- [What Home Assistant stores](#what-home-assistant-stores)
- [What is sent to Lockly, and when](#what-is-sent-to-lockly-and-when)
- [How Lockly GATTspeed talks to Lockly](#how-lockly-gattspeed-talks-to-lockly)
- [Diagnostics and the Report Log](#diagnostics-and-the-report-log)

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

When you lock or unlock your door from Home Assistant, Lockly GATTspeed sends the command directly to your lock over Bluetooth. Home Assistant stores the codes GATTspeed needs to do this.

## How the lock's messages are protected

GATTspeed encrypts every message it sends to your lock. Every model uses the same encryption, AES-128. GATTspeed works out the encryption key from your lock's master code and identifier. **The key is never sent over the air.** When a message includes the master code, the code itself appears only in a scrambled form inside the encrypted message.

GATTspeed can send your lock only the messages on this fixed list.

| Message | What GATTspeed can do |
|---|---|
| Status read | GATTspeed asks the lock for its current state, including the bolt position, battery level and door state. |
| Lock or unlock | GATTspeed sends the motor command for your model. If a command is for the wrong kind of lock, GATTspeed refuses it and never substitutes another command. |
| Activity log | GATTspeed reads the lock's record of who used it. |
| Notification settings | GATTspeed can read these settings. Its only change is to turn settings **on**, and it does that only when you tap "Correct the settings for me" in a [notice](troubleshooting-and-limits.md#notices-and-troubleshooting). |
| Wi-Fi power saving | GATTspeed can read the power saving setting. It can only change the setting to **normal**, and only when you tap "Correct the settings for me" in the notice. |

No setting lets GATTspeed reset your lock to factory settings, delete the lock, reset its Bluetooth module or update its firmware. GATTspeed cannot change the master code or delete a PIN, fingerprint or card. It also cannot change welcome mode, always-open mode, the number of factors needed to unlock the door, the duress code or your household Wi-Fi settings.

GATTspeed checks each message against the list twice, once before it builds the message and again before it encrypts it. It never writes codes to a log file.

The Visage Zeno refuses a recorded unlock that is sent again: re-sent 5 and 30 seconds later, it was refused both times and the bolt did not move.

**Home Assistant is the real boundary.** Anyone who can operate Home Assistant, or read the data it stores, can operate your lock, because the lock codes are stored there. Those codes give GATTspeed all the access it has.

Normally, you or your automations tell GATTspeed when to lock or unlock the door. GATTspeed sends a lock command on its own only for the [Home Assistant auto-lock](settings.md#auto-lock-the-home-assistant-auto-lock) or to retry a lock command that didn't succeed. [Using the lock](using-the-lock.md) explains how retries work.

## What Home Assistant stores

When you add your lock, GATTspeed fetches its codes from your Lockly account. Home Assistant keeps the following details in the lock's entry.

- The entry holds the lock's Bluetooth address and Bluetooth name, along with the **master code, the lock's identifier and the house code**.
- It records which Lockly home the lock belongs to and the name it has in the Lockly app. Four other details come from your account. They tell GATTspeed which model you have, what kind of hub it has, whether Wi-Fi is set up on the lock and whether another lock shares its name.

If you select [**Remember my Lockly sign-in**](settings.md#account-settings), GATTspeed saves your email address and a reusable password hash for the account. It discards the password you typed. Treat the hash like a password because Lockly accepts it for sign-in.

With **Remember my Lockly sign-in** off, GATTspeed can still keep your email address and session token for cloud updates. It doesn’t keep a reusable password hash.

The lock's settings record which [door contact](settings.md#door-contact-sensor) you use, the Home Assistant auto-lock delay, whether [Cloud Notifications](how-it-works.md#cloud-notifications) are on, and whether the [Report Log](#diagnostics-and-the-report-log) is on. You choose which locks notify each phone in the [Paddock](settings.md#phone-notifications-the-paddock).

Home Assistant stores people's names (newer-command locks) and credential labels (older-command locks) separately. GATTspeed keeps the names you type in **Logbook** separately from the names it reads from Lockly. It also remembers up to ten distinct former names for each person or slot. It keeps track of where GATTspeed last read the lock's activity log and which Bluetooth radio connected fastest. Other separate records hold the Cloud Notifications registration and the Lockly sign-in token that all your locks on the account share. When you [remove a lock](install-and-setup.md#removing-a-lock), GATTspeed deletes that lock's records. Removing the last lock on an account also removes its saved sign-in, session and Cloud Notifications registration from Home Assistant.

GATTspeed writes Report Log files in `<config>/lockly_gattspeed/reports/` only while you have the Report Log switched on. It never sends these files anywhere.

Home Assistant controls where it stores its configuration and whether that is encrypted.

**Your Lockly sign-in token.** Lockly issues a session token that lasts 24 hours. With **Remember my Lockly sign-in** off, GATTspeed can keep using that session for cloud updates past its expiry while an enabled lock on the account needs it. If Lockly refuses the session, GATTspeed clears it. Restarting Home Assistant alone doesn’t trigger a new sign-in.

## What is sent to Lockly, and when

GATTspeed contacts Lockly only to sign in, to fetch your lock's codes and its people's names or credential labels, and to manage Cloud Notifications if you turn them on.

| When | What GATTspeed sends to Lockly or Google |
|---|---|
| You add a lock, sign in again or turn on **Import names from Lockly** in [**Logbook**](settings.md#logbook) and press **Submit**, or GATTspeed fetches the codes again. | When it needs to sign in, GATTspeed sends your email address and password hash, both encrypted the same way as in the Lockly app. It sends your email address to request the account's lock list, which includes any credential labels Lockly supplies. To request a lock's list of people, it sends the lock's identifier and your account's user ID. Names you type in Home Assistant stay there. |
| Lockly refuses the token or GATTspeed needs a new session. | If you saved your sign-in, GATTspeed can sign in again with the password hash. If Lockly refuses that sign-in, GATTspeed stops trying. Without a saved sign-in, you’ll need to sign in again yourself. |
| Cloud Notifications starts. | GATTspeed opens one listen-only connection to Lockly's MQTT server for the lock status pushes. Once signed in, it sends only small messages to keep the connection open. It cannot send anything else or subscribe to anything else on that connection. |
| Cloud Notifications starts for the first time, starts with a new token or starts after its stored data has been cleared. | GATTspeed registers with Google's FCM server first. It then registers the device with Lockly, requests the list of channels and sends one request to add each lock. |
| Home Assistant restarts or a lock reloads. | Once registered, GATTspeed skips both sign-in and registration. If Cloud Notifications are on, it reopens the listen-only connection and checks in with Google's FCM server using the saved registration. |
| You turn off Cloud Notifications for a lock, remove the lock or sign in to a different account so the lock moves to that account. | GATTspeed uses the stored token to remove that lock's channel. When no locks remain, it deletes the device's registration at Lockly. It never signs in again to do this. |
| You select the fix in the ["no notifications" notice](troubleshooting-and-limits.md#notices-and-troubleshooting). | GATTspeed checks the lock's subscription. If you agree, it sends one request to subscribe again. |

GATTspeed sends nothing else to Lockly. It never sends a command, bolt state, activity record or Report Log to Lockly. Simply opening Home Assistant or its logs sends nothing.

GATTspeed never sends your password itself. It receives the master code and house code from Lockly and never sends either code back. It uses the lock's identifier in two places. The identifier tells Lockly which lock an account request is about and serves as the name of the lock's notification channel.

Your lock, the Lockly app and a Secure Link WiFi Hub or Secure Link with Matter Support can each communicate independently of GATTspeed. A lock with Wi-Fi reports its own changes to Lockly's server. If your phone has the Lockly app and Bluetooth is on, the app uploads the lock's activity log to Lockly. A Secure Link WiFi Hub or Secure Link with Matter Support relays commands from the app. GATTspeed does none of these things and [uses no hub](user-guide.md#what-you-need).

## How Lockly GATTspeed talks to Lockly

> **How Lockly GATTspeed talks to Lockly.** Lockly GATTspeed was independently implemented from a study of the Lockly Android apps. It is not made, approved or supported by Lockly. When it contacts Lockly's servers (to sign in, fetch your lock's codes and people's names, and register for Cloud Notifications), it sends the same requests the Lockly Android app sends, so Lockly's servers see it as the app on an Android phone. Cloud Notifications reach Home Assistant through Google's push service, as the app's notifications reach a phone. The connection to Google's push service is adapted from [firebase-messaging](https://github.com/sdb9696/firebase-messaging) by sdb9696 (MIT License).
>
> Locking and unlocking never go through Lockly's servers: they go over Bluetooth from Home Assistant to the lock. If Lockly changes its app or servers, signing in and Cloud Notifications may stop working until Lockly GATTspeed is updated. Locking and unlocking keep working with the codes already saved.

## Diagnostics and the Report Log

When you choose **Download diagnostics** on the lock's device page, GATTspeed hides the following details before it creates the file.

- It hides the lock's Bluetooth address and Bluetooth name, its master code, lock identifier and house code. The file shows no [one-time values](how-it-works.md#older-command-locks).
- It hides your email address and password hash, people's names and credential labels, your Lockly home and the lock's name in the Lockly app.
- It hides the door contact, the phones you chose for notifications, the Report Log file name and an old setting for your choice of Bluetooth radio.

The file still shows your lock's model, the kind of hub and whether Wi-Fi is set up.

Each lock has a **Report Log** switch. When you turn it on, GATTspeed writes a file you can attach to a GitHub issue when [reporting a problem](troubleshooting-and-limits.md#reporting-a-problem). GATTspeed hides identifying details before it writes them to the file.

- For Home Assistant users and people on the lock, the report keeps the first letter of each word in the name and replaces the rest with `x`. For example, "Mary" becomes "Mxxx". It treats PIN, fingerprint, card and eBadge names the same way. This masking also covers the names you type in **Logbook** and the former names GATTspeed keeps.
- The report identifies your lock by its model and a number. The name you gave it never appears.
- A Home Assistant entity ID keeps only its kind, such as `lock`. The rest of the ID is hidden.
- A Bluetooth address keeps only its first two and last two characters. In an email address, each word keeps its first letter, so `jane.doe@example.com` becomes `jxxx.dxx@exxxxxx.cxx`.
- An IPv4 address keeps only its first number. A home network host name keeps its ending.
- GATTspeed never writes codes, keys, passwords or tokens to the report.

The report still shows the times the door was used and the names you gave your Bluetooth radios, such as an ESPHome Bluetooth proxy. GitHub issues are public, so read the file before you attach it.

<!-- nav -->

---

Next: [Troubleshooting and limits](troubleshooting-and-limits.md) · [Back to the start of the guide](user-guide.md)
<!-- /nav -->

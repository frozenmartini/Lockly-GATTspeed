# How it works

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

<details open>
<summary><b>How it works</b> (this page)</summary>

*How GATTspeed uses the lock's single Bluetooth connection, how it chooses a radio, how the two lock families differ and how Home Assistant hears about changes it didn't make.*

- [How your lock works with Home Assistant](#how-your-lock-works-with-home-assistant)
  - [One connection at a time](#one-connection-at-a-time)
  - [When GATTspeed connects](#when-gattspeed-connects)
  - [How long it stays connected](#how-long-it-stays-connected)
  - [Radios: which one carries the connection](#radios-which-one-carries-the-connection)
  - [Newer-command locks](#newer-command-locks)
  - [Older-command locks](#older-command-locks)
- [How Home Assistant hears changes (the feeds)](#how-home-assistant-hears-changes-the-feeds)
  - [Door sensor](#door-sensor)
  - [Apple Home broadcast](#apple-home-broadcast)
  - [Cloud Notifications](#cloud-notifications)
  - [Bluetooth broadcast](#bluetooth-broadcast)
  - [How long it takes](#how-long-it-takes)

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

## How your lock works with Home Assistant

When you lock or unlock your door from Home Assistant, Lockly GATTspeed sends the command directly to the lock over Bluetooth. A lock or unlock never goes through Lockly's servers. This section explains when GATTspeed connects, how long it stays and how it chooses a [Bluetooth radio](#radios-which-one-carries-the-connection). Some of the reads it makes depend on which family your lock belongs to. The guide calls them [newer-command locks and older-command locks](user-guide.md#a-supported-lock).

### One connection at a time

Your lock accepts **one Bluetooth connection at a time**. While GATTspeed is connected, the Lockly app on your phone, an Apple Home hub and a Lockly Secure Link WiFi Hub or Secure Link with Matter Support all have to wait.

If the Lockly app can’t connect to an older-command lock over Bluetooth, try again as soon as GATTspeed finishes. On a newer-command lock, allow another minute for GATTspeed to disconnect.

### When GATTspeed connects

GATTspeed connects when it needs to send a command or read the lock.

- You can send a lock or unlock command from a dashboard, by voice or through an automation.
- The Home Assistant auto-lock starts a timer when your [door contact](settings.md#door-contact-sensor), a separate sensor on the door, reports that the door has shut. On an older-command lock, GATTspeed waits until the delay ends before connecting to send the lock command.
- On a newer-command lock, GATTspeed reads the lock’s history when the [door sensor](#door-sensor) reports that the door has opened or closed. On an older-command lock, door movement alone never starts a read or a connection.
- When [a feed](#how-home-assistant-hears-changes-the-feeds) calls for a read, GATTspeed checks what changed or who used the lock. A feed is how GATTspeed hears about a change it didn’t make.
- When Home Assistant starts or you reload the entry, GATTspeed briefly connects to each lock to check its current state. This is called a status read. GATTspeed lets go as soon as it finishes.
- GATTspeed also makes routine reads. The sections on newer-command locks and older-command locks below explain which reads your lock needs.

On both lock families, GATTspeed keeps the connection between [attempts to unlock](using-the-lock.md). On a newer-command lock, it also reuses the connection for another attempt to lock if the next try falls within the minute described below. On an older-command lock, it lets go after each attempt to lock and reconnects for the next one.

If the connection drops, for example because the lock goes out of range, GATTspeed waits until it needs the lock again before reconnecting.

### How long it stays connected

On an **older-command lock**, GATTspeed lets go as soon as it finishes a read or confirms a command. The lock stops broadcasting while GATTspeed is connected and starts again about half a second after GATTspeed lets go.

On a **newer-command lock**, GATTspeed keeps the connection for **60 seconds** after a command or a read marked *Yes* below. During that minute, GATTspeed can use the same connection again. If there’s no more work, it lets go when the minute ends. You can’t change this interval.

Each time GATTspeed finishes a task marked *Yes*, the minute starts again. A routine read leaves the original end time unchanged. If GATTspeed connected just for the routine read, it lets go as soon as the read finishes.

While connected, GATTspeed sends a small keep-alive message every 8 seconds. Otherwise the lock would drop the connection after about 10 seconds of silence. These messages don’t restart the minute.

| What GATTspeed does | Does this start or restart the minute on a newer-command lock? |
|---|---|
| It sends a lock or unlock command and confirms the result. | Yes |
| It makes a Home Assistant auto-lock attempt or a [later attempt to lock](using-the-lock.md#when-a-lock-does-not-succeed). | Yes |
| It reads the lock when the door opens or closes. | Yes |
| It reads the lock for a person’s name, after an [Apple Home broadcast](#apple-home-broadcast) or in response to another change. | Yes |
| It reads the lock when Home Assistant starts or you reload the entry. | No |
| It makes the daily status read or the daylight saving read. | No |
| It checks the lock’s notification settings. | No |
| It checks whether the lock’s own timer (the hardware auto-lock) has locked the door again, checks a lock with no door contact or checks for a jam. | No |
| It makes the 6-minute read for [Cloud Notifications](#cloud-notifications). | No |
| It reads the lock at the end of the minute. | No |

On an older-command lock, GATTspeed also lets go straight after it reads the history to catch up on a missed [Bluetooth broadcast](#bluetooth-broadcast).

Without a door contact, GATTspeed checks the lock every 30 seconds while it’s already connected. It never connects just for this check. On an older-command lock, the connection usually ends before the first check is due.

The **Link** diagnostic sensor shows *on* while GATTspeed has a Bluetooth connection to the lock. It normally shows *off* between connections, and *off* is not a fault. The lock entity stays available while disconnected, and GATTspeed connects when you send a command. Link itself is always available, even when GATTspeed can't reach the lock. It tells you only whether GATTspeed is connected. It doesn't measure signal strength or range.

### Radios: which one carries the connection

GATTspeed can reach your lock through any of Home Assistant's Bluetooth radios that can make a connection. A radio can be the machine's built-in Bluetooth adapter, a USB adapter or an ESPHome Bluetooth proxy.

Your lock sends a short Bluetooth signal about twice a second so phones and radios can find it. GATTspeed listens through all of Home Assistant's radios and learns when to expect the next signal. It sends nothing to the lock while it listens.

1. When it needs a connection, GATTspeed asks up to three radios to try at the same time. It chooses radios that have heard the lock clearly recently and gives priority to those that connected fastest before.
2. GATTspeed times each request to reach the lock just before the lock's next signal.
3. GATTspeed uses the first radio that connects and tells the others to stop.
4. If none connects, GATTspeed pauses briefly and tries again. If fewer than three radios hear the lock well, it includes other radios that can hear it. It keeps trying for up to 60 seconds, or until the waiting command's own 60 seconds run out.

GATTspeed chooses the radio for you; there is no radio setting. For each lock, it keeps the average time each radio took over its last 20 connections. A failed connection counts as slow, so that radio moves down the list. GATTspeed forgets records older than 30 days and learns how well a proxy works again if you move or replace it. It learns only from use and never tries an unknown radio on a real command just to test it.

If your lock is hard to reach, place an ESPHome Bluetooth proxy near it. Even a proxy that can only listen helps GATTspeed time its connection requests through other radios.

A proxy running **ESPHome 2026.10.0 or later** stops trying to connect as soon as GATTspeed tells it to stop. Older proxies still work. GATTspeed lets each attempt on an older proxy finish by itself because repeated requests to stop can jam an older board. The Bluetooth library allows up to about 20 seconds for the attempt. Other radios can keep trying while GATTspeed waits to use that proxy again.

While GATTspeed tries to connect for a command, your lock entity shows **Locking…** or **Unlocking…**. GATTspeed waits up to 60 seconds for a connection and starts a fresh attempt one second after each failure. If time runs out, GATTspeed hasn't sent the command. It keeps trying to lock, or tells you if it couldn't unlock. See [what happens after a failed command](using-the-lock.md).

If GATTspeed can't reach the lock when Home Assistant starts, the lock's entities show as unavailable. Home Assistant automatically retries setup later.

After GATTspeed sends a lock or unlock command, the **Radio** diagnostic sensor shows which radio carried it, what happened and how long the lock took to answer. You'll also see a result if GATTspeed couldn't connect.

| What Radio shows | What happened |
|---|---|
| `Proxy by the door · Unlock · 2.0 s` | The lock unlocked. |
| `Proxy by the door · Unlock refused · 1.2 s` | The lock refused the command. |
| `Proxy by the door · Lock jammed · 4.0 s` | The lock answered that it couldn't move the bolt. |
| `Proxy by the door · Unlock, no answer · 60 s` | GATTspeed sent the command but couldn't read an answer. |
| `Unlock · could not connect · 60 s` | No radio reached the lock, so GATTspeed didn't send the command. The line has no radio name. |

Each attempt to lock gets its own line. If an unlock takes several attempts, you'll see one line at the end with the total time. Reads and the connection at startup don't write a line. The radio shown is the one that carried the last command GATTspeed sent. The sensor keeps its last line across a restart.

The attributes are `radio`, `command` (`lock` or `unlock`), `result` (`success`, `refused`, `jammed`, `no_answer` or `could_not_connect`) and `seconds`.

### Newer-command locks

The [lock family table](user-guide.md#a-supported-lock) lists the newer-command models. You can also [look up your lock by its model code](supported-models.md#find-your-lock-by-name).

GATTspeed can send a command as soon as it connects. Each command includes the current time, so the lock can tell a fresh command from an old one. GATTspeed doesn't need to read the lock first. [Security and privacy](security-and-privacy.md) explains how this works.

A status read tells GATTspeed the bolt position, battery level, hardware auto-lock delay, model and firmware. GATTspeed makes this read at the following times.

- It reads the lock when Home Assistant starts or the lock's entry reloads.
- Once a day, it connects, reads the lock and lets go at once. If the read fails, it tries again an hour later.
- It makes the same read at each daylight saving change in Home Assistant's time zone.

If your lock has Wi-Fi set up, GATTspeed also checks the lock's notification settings during the daily read. See [the lock's settings](settings.md#cloud-notifications) and [notices and troubleshooting](troubleshooting-and-limits.md#notices-and-troubleshooting).

Every time GATTspeed reads the status, it sends the current time in Home Assistant's time zone. The lock sets its clock to that time, so its clock gets set once a day and at each daylight saving change. GATTspeed reads the times in the lock's log in that same time zone.

In a newer-command lock's log, each record names a person on your Lockly account.

A newer-command lock can use three of the [feeds that bring changes into Home Assistant](#how-home-assistant-hears-changes-the-feeds). The **door sensor** works across the family. The **Apple Home broadcast** works only on the Visage Zeno, Secure Pro Zeno, PIN Genie Pro Zeno and Vision Zeno, while paired to Apple Home. **Cloud Notifications** are available, and optional, when the lock's own Wi-Fi is set up.

The fourth feed, the Bluetooth broadcast, doesn't apply here. The Visage Zeno carries no record in its Bluetooth signal.

GATTspeed gets the bolt position from the lock's [lock status push](#cloud-notifications) without connecting to the lock. A lock status push never makes GATTspeed connect, except in two cases. Both are explained under [how Home Assistant hears changes](#how-home-assistant-hears-changes-the-feeds).

- If only one of Lockly's two messages has arrived half a second after a change, GATTspeed reads the lock for the person's name. It connects if needed and keeps the usual minute afterwards.
- If six minutes have passed since the lock status push and GATTspeed still hasn't read the lock's record of that change, it connects, reads the log and lets go at once.

If GATTspeed is still connected at the end of the minute and a lock status push changed the bolt position shown since its last read, it reads the log once before it lets go.

The four models that support Apple Home broadcast every change in bolt position, including changes made by a command from GATTspeed. What happens when GATTspeed hears the announcement depends on where you paired the lock.

- If you paired it to an Apple Home hub (an Apple TV or HomePod), GATTspeed lets go immediately so the hub can read the lock. It waits until the lock has been quiet for at least 4 seconds and has counted the change, up to a total of 15 seconds. Any work that was waiting can then connect. If GATTspeed was connected before the announcement, it connects again. You may see the confirmation of your command, the Home Assistant auto-lock or the [Logbook entry](using-the-lock.md#the-logbook-sensor) later because of that wait.
- If you paired the lock to Home Assistant through its HomeKit Device integration, there's no hub waiting to read the lock. GATTspeed does not let go of the lock for these announcements, and the connection works as on a lock without Apple Home.

GATTspeed follows the pairing the lock reports. You can see which pairing it detected on the **Apple Home** page in [the lock's settings](settings.md#apple-home). If you move the lock from HomeKit Device to an Apple Home hub, delete or disable the lock's HomeKit Device entry. An active entry makes GATTspeed treat Home Assistant as the hub.

Even if you set the Home Assistant auto-lock to 0 seconds, GATTspeed can still wait up to 15 seconds for an Apple Home hub before it locks the door.

### Older-command locks

The [lock family table](user-guide.md#a-supported-lock) lists the older-command models. You can also [look up your model code](supported-models.md#find-your-lock-by-name).

Most older-command locks expect a one-time value in each command. The lock gives GATTspeed that value when it reads the status.

1. As soon as GATTspeed connects for a command, it reads the lock's status to get the value it needs to build the command. It makes this read on every new connection.
2. GATTspeed uses the same value for later commands on that connection until the lock refuses one. The refusal could mean the value is stale or the lock's codes are wrong. The lock gives the same answer for both.
3. After a refusal, GATTspeed reads the status again and immediately sends the command once more. It stops after a second refusal in a row. See [the messages you may see](using-the-lock.md#messages).
4. Whenever the lock fails to answer the status read, GATTspeed doesn't send the command. [Using the lock](using-the-lock.md) explains what happens next.

The first command on a connection takes a little longer because GATTspeed has to connect and read the status first. The time from the press to the lock's answer is 2.2 to 7.4 seconds (median 3.6 seconds). The command itself took 1.7 to 2.1 seconds (median 1.85 seconds). The rest was the connection and the status read.

The **Vision Elite** is the exception. Its commands carry the current time, as on a newer-command lock. GATTspeed skips the status read before a command but still needs it before reading the log.

Older-command locks have no daily status read. GATTspeed already reads the status on almost every connection to get the one-time value for a command or a log read. Each status read sets the lock's clock to Home Assistant's local time. At a daylight saving change, GATTspeed reads the status only if it's already connected. Otherwise the next connection's status read sets the new hour.

An older-command lock sends its whole log in one reply, covering about the last 50 records. A record identifies the slot used for a PIN, fingerprint, eBadge or RFID card. GATTspeed shows the name you typed for that slot or the label it read from Lockly. You can enter or import those labels in [**Logbook**](settings.md#logbook).

Your lock’s **Bluetooth broadcast** carries the bolt position and the latest activity record. Choosing a **door sensor** also counts when GATTspeed checks whether your lock has a [feed](#how-home-assistant-hears-changes-the-feeds) for the Logbook and automations. This family has neither Cloud Notifications nor Apple Home.

About twice a second, the lock sends a short Bluetooth signal with the bolt position and its newest record, including the record number, who used the lock and how. GATTspeed listens through Home Assistant's radios without connecting. You don't have to set anything up. The first time GATTspeed hears a readable record after startup, it begins using the broadcast as a feed.

When someone uses a key, a PIN code, a fingerprint or the touch screen at the door, the lock sends two messages a few seconds apart.

1. The first message has the new bolt position but still carries the previous record. You see the new state straight away. If it shows *Locked*, there's nothing on screen to tell you that the state still needs confirmation. Until GATTspeed reads the lock, the Home Assistant auto-lock and the [retries after a lock command](using-the-lock.md#when-a-lock-does-not-succeed) don't count the door as locked when deciding whether to send a lock command. There's no automation event or Logbook entry yet.
2. The second message carries the new record, so GATTspeed knows who used the lock and how. You get the automation event. If the Logbook is on, you also get a Logbook entry showing the time GATTspeed heard the first message.

For a Bluetooth command from GATTspeed, the Lockly app, a hub or an eBadge, the lock sends one message with the record. For GATTspeed's own command this usually adds nothing because GATTspeed has already read that record to confirm the command.

If a record number is missing, or the first record after startup differs from the last one GATTspeed knew about, GATTspeed shows the latest bolt position at once. It then connects, reads the log once and lets go as soon as it finishes. Each time it reads the log, it checks the records against the broadcast. If the two disagree, GATTspeed uses log reads and stops using the broadcast until the next restart.

You can see [how long the messages take to arrive](#older-command-locks-1) below.

GATTspeed can use the broadcast on any lock that sends a readable record. If the signal carries no record, GATTspeed has to read the lock’s history to find out who used it and how. Opening or closing the door won’t start that read.

**Lockly Secure Link hubs.** If you have a Secure Plus, Model 7S, Model 6S or Access Touch Pro, you can use a Lockly Secure Link WiFi Hub or Secure Link with Matter Support to reach it over Wi-Fi from the Lockly app. GATTspeed communicates directly with the lock and never uses the hub or its notifications. Keep your Lockly app: firmware updates and Lockly's own features come through it. If you have a hub, keep it too: the Lockly app uses it to reach the lock when you are away from home.

- When you send a command through the hub from the Lockly app, the hub takes the lock's Bluetooth connection. GATTspeed can't connect or hear the lock's broadcast during that time. The hub holds the connection for about 20 seconds per command. If you send a command from Home Assistant then, GATTspeed keeps trying within the command's 60 seconds.
- The hub has to wait for GATTspeed to let go before it can send an unlock notification to your phone. If you unlock and then lock again by hand while the hub is waiting, you may never get the notification. GATTspeed lets go of an older-command lock as soon as it finishes. Only a newer-command lock can stay connected for up to 60 seconds afterwards.
- A lock paired to a Secure Link WiFi Hub or Secure Link with Matter Support works with GATTspeed for setup, lock and unlock.

The Vision Zeno and Vision Elite have their own camera hub, which doesn't use the lock's Bluetooth connection.

## How Home Assistant hears changes (the feeds)

When you lock or unlock the door from Home Assistant, GATTspeed knows the result as soon as the [lock answers the command](using-the-lock.md). GATTspeed needs another way to hear about a local operation at the door, such as using a key, PIN code or fingerprint. It also needs one for a remote operation such as sending a command from the Lockly app. The same goes for the lock's own hardware auto-lock.

A **feed** tells Home Assistant about a change it didn’t make. The **Basic feed** in the lock’s settings covers commands from Home Assistant itself. The table shows how GATTspeed learns about other changes and where a door sensor can help.

| Feed | Newer-command locks | Older-command locks | What you set up |
|---|---|---|---|
| **Door sensor** | Door movement prompts GATTspeed to read the lock. | The contact lets you use the Home Assistant auto-lock. Lock updates come from the Bluetooth broadcast. | Choose your door contact in [the lock’s settings](settings.md). |
| **Apple Home broadcast** | The Visage Zeno, Secure Pro Zeno, PIN Genie Pro Zeno and Vision Zeno send it while paired to Apple Home. | No | GATTspeed follows what the lock announces automatically. |
| **Cloud Notifications** | The lock needs its own Wi-Fi set up in the Lockly app. | No | Open [**Cloud feed**](settings.md#cloud-notifications) and turn on **Receive cloud updates**. It’s off by default. |
| **Bluetooth broadcast** | No (the Visage Zeno's signal carries no record) | Yes | No setup is needed. |

The descriptions on this page assume you've left [**Enable Logbook**](settings.md#logbook) on. Turning it off stops new Logbook entries for this lock. Its automation events and phone notifications still use the same feeds and filters.

Even if several feeds hear the same change, you get one automation event. The first feed to hear the change sends the event, and the others confirm it. The Logbook entry always comes from the lock's own record of the change. GATTspeed can read that record from the log or hear it in the Bluetooth broadcast. That's why you may see the Logbook entry later than the event.

If your lock has no feed, GATTspeed writes no new Logbook entries and sends no `lockly_gattspeed_event`. GATTspeed would read the history too rarely to keep up. The lock entity still updates when GATTspeed reads the lock during its own commands, while it's connected and, on newer-command locks, once a day.

GATTspeed counts the lock as having a feed as soon as any of the following happens.

- You choose a door contact. This counts on both families, even though GATTspeed reads the history in response to door movement only on newer-command locks.
- The lock reports that it's paired to Apple Home.
- The cloud feed is running and GATTspeed has received a lock status push that changed the bolt position shown in Home Assistant. GATTspeed remembers that report across restarts.
- GATTspeed hears one readable Bluetooth broadcast record after Home Assistant starts.

See [the Logbook sensor](using-the-lock.md#the-logbook-sensor) and [Lockly Dispatch Automation](automations.md) for how to use these updates. You can also [listen for the event on Home Assistant’s event bus](automations.md#the-event-lockly_gattspeed_event).

To use Cloud Notifications, turn on **Receive cloud updates** under [**Cloud feed**](settings.md#cloud-notifications).

### Door sensor

If you have a door or window contact fitted to this door and it’s already in Home Assistant, choose it under **Door sensor** in [the lock’s settings](settings.md). The contact tells GATTspeed whether the door is open or shut. The lock itself can’t reliably tell you that.

On either lock family, choosing a contact lets you use the Home Assistant auto-lock and qualifies the lock for the Logbook and automation events. GATTspeed stops its 30-second status checks and watches for the [hardware auto-lock](settings.md#the-hardware-auto-lock) to lock the door again after an unlock. Other scheduled reads, such as the daily status read on a newer-command lock, continue as usual.

**On an older-command lock**, GATTspeed gets the lock state and activity record from the Bluetooth broadcast. It uses the record for the automation event, the Logbook entry and any phone notifications you’ve set up. Opening or closing the door alone never makes GATTspeed connect to the lock or read it, even with the Home Assistant auto-lock on.

If you use the Home Assistant auto-lock, the delay starts when the contact reports that the door has shut. GATTspeed waits until the delay ends before it connects. On a Secure Plus Deadbolt, a new Bluetooth connection adds about 2 seconds to the delay. The median was 2.1 seconds and the 10th to 90th percentile range was 1.0 to 6.7 seconds.

Suppose you unlock by hand and GATTspeed misses the broadcast. Home Assistant might still show **Locked**. A **Locked** reading more than 5 seconds old won’t cause GATTspeed to skip the Home Assistant auto-lock. On locks that require a status read before a command, GATTspeed checks the bolt again when it connects. If the bolt is already locked, it lets go.

After sending the lock command, GATTspeed requests the lock’s full activity log over Bluetooth to confirm the result, then lets go. If the missed unlock is still in the log and the Logbook is enabled, GATTspeed can add that entry too.

**On a newer-command lock**, the contact tells GATTspeed when to read the lock’s history. GATTspeed starts at most one door sensor read every 2 seconds.

1. When the door opens, GATTspeed connects if necessary and reads the history.
2. When the door closes, GATTspeed reads the history again straight away unless the opening read is still running. If the Home Assistant auto-lock is waiting to lock, its command and the check afterwards take the place of a separate read when the door closes.

The read gives you the lock state. When GATTspeed finds a new record, the event and Logbook entry tell you how the lock was used and who used it, if known. For example, you might see “Mary unlocked by PIN pad”. GATTspeed also sends a notification to each phone in the [Paddock](settings.md#phone-notifications-the-paddock) whose rules match.

What you see from the door sensor feed on a newer-command lock depends on whether the door moves and whether GATTspeed can read the lock.

- If the door stays shut, you can turn the key from outside after closing it or press the lock button on the touch screen without the contact hearing anything. GATTspeed hears about the change the next time the door moves or it sends a command. A newer-command lock's daily status read also corrects the state. Another feed can pick up the change sooner if your lock has one.
- If the door moves while GATTspeed is already working with the lock, for example to confirm its own command, that work reads the lock. GATTspeed skips the second read.
- If the lock doesn't answer, GATTspeed tries the read up to four times. If it can't connect at all, it stops and tries again the next time the door moves. You won't see a notice.
- If the contact shows as unknown or unavailable, GATTspeed skips the read and cancels any Home Assistant auto-lock that's waiting.

### Apple Home broadcast

When paired to Apple Home, a Visage Zeno, Secure Pro Zeno, PIN Genie Pro Zeno or Vision Zeno announces every bolt change over Bluetooth so Apple Home can hear it. All four are newer-command locks. GATTspeed hears those announcements too. The feed needs no setup and works only while the lock reports that it's paired. You can see which pairing GATTspeed found on the **Apple Home** page in [the lock's settings](settings.md#apple-home).

Each time the bolt moves, the lock sends a short series of encrypted Bluetooth broadcasts. GATTspeed can detect them through Home Assistant’s Bluetooth adapters and proxies. It predicts the new lock state without decrypting the message. When you pair directly with Home Assistant, the **HomeKit Device** integration can separately read the encrypted state.

1. If the last known state was **Locked**, GATTspeed shows **Unlocked** as soon as it detects the new broadcast, and vice versa. This prediction is called an optimistic update. GATTspeed skips it for its own commands and when a lock status push has already reported the change.
2. The new state still needs a read to confirm or correct it. If no read has done that within 60 seconds, GATTspeed requests one. It tries up to three times, a minute apart.

Where you paired the lock determines when GATTspeed can read its history.

- If you paired the lock through HomeKit Device on this Home Assistant installation, there is no hub to wait for. GATTspeed waits up to one second for the lock status push of the same change. If the push doesn't arrive, or if the new state still needs confirmation, GATTspeed reads the history.
- If you paired the lock to an Apple TV or HomePod, the hub reads the lock after each change. The lock takes [one Bluetooth connection at a time](#how-your-lock-works-with-home-assistant), so GATTspeed lets go at once. It waits until the lock has been quiet for 4 seconds and its broadcast shows it has counted the change, up to a total of 15 seconds. Then it reads the history. If it was connected before the announcement, it connects again.

The regular Apple Home broadcast also includes a change counter. If GATTspeed misses the announcements, it starts a read when it hears that the counter has advanced.

You see the new lock state immediately, before it's confirmed. The read that follows brings the event, the Logbook entry and the phone notification. If Cloud Notifications are on, the lock status push usually sends the event first. The Logbook entry then comes from a later read, as described under Cloud Notifications below.

An Apple Home hub can delay GATTspeed commands, including the Home Assistant auto-lock, and the read that supplies the Logbook entry. Pairing directly with Home Assistant’s **HomeKit Device** integration avoids that wait. If you use **Apple Home Key**, keep the hub pairing.

Older-command locks have no Apple Home broadcast. On locks that do, if three reads in a row prompted by the change counter find nothing new, GATTspeed stops using the counter to start reads for 30 minutes.

### Cloud Notifications

When a newer-command lock has its own Wi-Fi, it tells Lockly's servers each time it locks or unlocks. With **Cloud Notifications** on, GATTspeed listens as another device on your account and hears what the Lockly app on your phone hears. This feed is optional and only listens. Locking and unlocking never go through Lockly's servers.

GATTspeed needs the lock’s own Wi-Fi, **Receive cloud updates** turned on under [**Cloud feed**](settings.md#cloud-notifications) and a working Lockly session. You can leave **Remember my Lockly sign-in** off. [Account settings](settings.md#account-settings) explains when you’ll need to sign in again. Changes take effect as soon as you save, without a restart.

GATTspeed listens for two messages from Lockly for each change.

1. When the bolt moves, the lock tells Lockly's server over its own Wi-Fi. Lockly's MQTT server then sends the **lock status push**, and GATTspeed hears it over a listen-only connection to that server. The push says where the bolt is and how it moved, but doesn't name the person. The state in Home Assistant updates as soon as the push arrives. The automation event says how the lock moved and, for a person's entry, waits briefly for their name as described below. The push also confirms GATTspeed's own commands.
2. Lockly's notification is the message you see in the Lockly app on your phone, such as "Front Door is unlocked by Mary". Lockly sends it through Google's FCM server (Firebase Cloud Messaging) to Android phones, and through Apple to iPhones. GATTspeed registers as one more Android phone on your account, so it receives the same notification through Google's FCM server. Home Assistant's notices call this path the Lockly Cloud Notification Server. It supplies only the person's name and never changes the bolt position shown.

If someone uses the PIN pad, a fingerprint, Face ID, an RFID card, an eBadge, Alexa or Google, the lock status push doesn't say who it was. Dispatch, which sends the automation event and the phone notification, waits briefly for a name. A few PIN pad and Fingerprint uses never wait, because the lock records no person for them: a lock pressed on the keypad, for example, or a guest's, staff member's or temporary user's code or fingerprint.

- Lockly's notification usually names the person a fraction of a second after the lock status push. Dispatch can then send the event with the name.
- If there's still no name half a second after the lock status push, GATTspeed reads the lock's history for it, connecting if needed.
- The event waits at most 4 seconds. If there's still no name, Dispatch sends the event once, without one. If Lockly's notification arrives and names nobody, Dispatch sends the event immediately without a name.
- If a phone in the Paddock wants notifications for that method on this lock, Dispatch can wait until the read finishes before sending them, up to 30 seconds.
- Sometimes Lockly's notification comes first. If the lock status push hasn't arrived half a second later, GATTspeed reads the change itself from the history, but only if the notification names someone other than the admin, the state shown differs from the one in the notification and GATTspeed has no command in progress.

Events for a key, the thumbturn, the touchscreen or the Lockly app never wait for a name. Events for an automatic lock also go out straight away. For a lock or unlock sent from the Lockly app, GATTspeed shows the name of the person listed as **Admin** for that lock. That’s who “The admin” means in a Lockly notification, even if you signed in to GATTspeed as a **Sub Admin**. Other actions from the Lockly app send an event without a name. GATTspeed matches other names against the names it read from Lockly. If it finds the slot, it can show the [name you typed in **Logbook**](settings.md#logbook).

The Logbook entry comes from the lock’s own activity log. Neither cloud message supplies the record. GATTspeed can read it when a door sensor reports that the door opened, after sending a command, when it looks up a name or just before it disconnects.

If the record still hasn't been read 6 minutes after the lock status push, GATTspeed connects once, reads the history and lets go at once. That read doesn't send a second event. A read for a person's name keeps the connection for [the usual 60 seconds](#how-long-it-stays-connected) afterwards.

Several things affect which changes and names reach you through Cloud Notifications.

- The lock reports only what its notification switches in the Lockly app allow. If they're all off, the lock reports nothing. If some are off, the changes they cover arrive late or never arrive. Home Assistant shows [a notice](troubleshooting-and-limits.md#notices-and-troubleshooting) when a switch needs changing.
- If a lock status push never arrives, the other feeds and reads pick up the change just as they would if Cloud Notifications were off.
- If two locks on your Lockly account share a name, GATTspeed ignores Lockly's notification for both because it identifies the lock only by name. The lock status push still works, and GATTspeed gets the person's name from the lock's record. You'll see this explained on the Cloud Notifications page in [the lock's settings](settings.md).
- Older-command locks don't use Cloud Notifications. GATTspeed ignores Lockly's notifications for an older-command lock.
- If your lock reaches the internet through a Lockly hub instead of its own Wi-Fi, its settings have no **Cloud Notifications** entry.
- If Lockly refuses the saved sign-in, Cloud Notifications stop for that account until you [sign in again](troubleshooting-and-limits.md#when-lockly-refuses-the-saved-sign-in).

If the lock reports three changes in a row over Wi-Fi without a matching notification, Home Assistant shows a repair notice. See [the fix for missing notifications](troubleshooting-and-limits.md#the-fix-for-no-notifications-from-the-lockly-cloud-notification-server).

### Bluetooth broadcast

On an older-command lock, GATTspeed can hear the bolt position and the lock's newest log record in its Bluetooth broadcast. The record tells you who used the lock and how. GATTspeed listens through the same radios it uses to connect to the lock, but doesn't need a connection to hear the record. You don't have to set anything up.

The Secure Plus Deadbolt sends its record in the broadcast. The Visage Zeno's broadcast carries no record, so it doesn't use this feed.

For a local operation, such as using a key, a PIN code, a fingerprint or the touch screen, the lock sends two messages a few seconds apart. Its own hardware auto-lock also sends two messages.

1. The first message gives GATTspeed only the new bolt position. You see the new state straight away. If the state shows locked, GATTspeed still needs a read to confirm it before it counts the door as locked when deciding whether to send a lock command.
2. The second message carries the record of who used the lock and how. This is when you get the event, the Logbook entry and the phone notification.

A Bluetooth command from GATTspeed, the Lockly app, a hub or an eBadge takes just one message. The state, event and Logbook entry arrive together.

The broadcast has no timestamp. GATTspeed dates the Logbook entry from the time it heard the message. For an operation with two messages, it uses the time of the first one. You'll see the Logbook entry appear a few seconds after the time it shows.

GATTspeed checks the history if it hears a skipped record number, the first record after a restart, when it is not the last one GATTspeed already knows, or a record it can't place. You see the bolt position from the message immediately. GATTspeed then connects, reads the history once and lets go.

GATTspeed can discover a missed record from the next broadcast or the next time it reads the lock’s activity log, for example after the Home Assistant auto-lock sends a command. It doesn’t run a timer to look for missed broadcasts. The lock sets the broadcast timing, so GATTspeed can’t shorten the delay shown below.

If a history read ever disagrees with the broadcast, GATTspeed uses the lock's history and stops using the broadcast until the next restart. You won't see a notice.

### How long it takes

The tables give the typical range (10th to 90th percentile) and the median. Where only a median exists, the table says "about" and the figure.

Unless a row says otherwise, the clock starts at the time in the lock's own history. The lock records only whole seconds, so allow about a second either way. The phone notification column tells you when GATTspeed sent the notification.

#### Newer-command locks

These timings are for a Visage Zeno with Cloud Notifications on. For the door sensor rows, the clock starts when the door moves.

| Feed and action | Lock state | Event | Logbook entry | Phone notification |
|---|---|---|---|---|
| Door sensor, door opens while GATTspeed is disconnected | The state updates at the read, 1.1 to 2.2 seconds after opening (median 1.35 seconds). | At the same read | 1.1 to 3.0 seconds from opening (median 1.3 seconds) | With the event |
| Door sensor, door opens while GATTspeed is connected | The read comes about 0.8 seconds after opening. | The same read sends the event when it finds a new record. | About 0.8 seconds | With the event |
| Door sensor, door closes without Home Assistant auto-lock | The read comes about 0.8 seconds after closing. | The same read sends the event if it finds a new record. | At the same read, if it finds a new record | With the event |
| Cloud Notifications, key unlock | 1.0 to 2.0 seconds (median 1.45 seconds) | 1.3 to 2.5 seconds (median 2.1 seconds) | The read when the door opens brings the Logbook entry in 2.7 to 11.4 seconds (median 3.8 seconds). | With the event |
| Cloud Notifications, key lock, touchscreen or hardware auto-lock while the door stays shut | About 2.1 seconds | About 2.8 seconds | The Logbook entry comes from the read before GATTspeed lets go at about 63 seconds or from the 6-minute read. | With the event |
| Cloud Notifications, face or fingerprint | About 2.6 seconds | The event includes the name at about 3.5 seconds. | The next read brings the Logbook entry at about 9.4 seconds. | With the event, including the name |
| Cloud Notifications, command from the Lockly app that GATTspeed didn't send | About 4.5 seconds | 0.3 seconds after the lock status push | The 6-minute read brings the Logbook entry at about 6 minutes. | With the event |
| Apple Home broadcast, lock paired to this Home Assistant installation | The state changes at about 3.1 seconds. | The lock status push brings the event 0.9 seconds after the state changes. | The Logbook entry comes at the next read. It comes 1.6 seconds after the state changes when the door opens, or at the 6-minute read. | With the event |
| Apple Home broadcast, same pairing with Cloud Notifications off | The state changes on the announcement, as above. | The read after the state changes brings the event. | The same read brings the Logbook entry. | With the event |
| Apple Home broadcast, lock paired to an Apple Home hub | The state changes on the announcement. | The event follows the read after the hub lets go. | At the same read | With the event |
| No feed hears the change because the door stays shut and there's no Cloud Notifications or Apple Home feed. | The state updates when the door next moves, GATTspeed next sends a command or the daily status read takes place. | At the next history read | At the next history read | With the event |

Lockly's notification arrives 0.10 to 0.24 seconds after the lock status push (median 0.17 seconds). For face and fingerprint entries, it names the person about 0.19 seconds after the push.

When the lock is paired to this Home Assistant installation, GATTspeed waits 0.0 to 0.4 seconds for the lock status push after an Apple Home announcement (median 0.0 seconds). The limit is one second.

#### Older-command locks

These timings are for a Secure Plus Deadbolt. The times start when the lock records the activity. Opening or closing the door doesn’t start a separate read.

| Feed and action | Lock state | Event | Logbook entry | Phone notification |
|---|---|---|---|---|
| Bluetooth broadcast, key, PIN code, fingerprint, touch screen or hardware auto-lock | The unconfirmed state appears in 5.7 to 9.4 seconds (median 7.5 seconds). | 10.1 to 18.5 seconds (median 12.7 seconds) | With the event | GATTspeed sends it in 10.6 to 18.3 seconds (median 13.6 seconds). |
| Bluetooth broadcast, command from an eBadge or the Lockly app that GATTspeed didn't send | Everything arrives together at about 4.4 seconds. | With the state | With the state | With the event |
| Door sensor, door opens or closes | Door movement alone starts no connection or read. The Bluetooth broadcast supplies the lock state. | GATTspeed sends the event when it hears the activity record. | The entry appears with the event. | GATTspeed sends the notification with the event. |

The two messages from the older-command lock come 2.5 to 6.1 seconds apart (median 5.4 seconds). Almost all of the delay comes from the lock's broadcast. GATTspeed sends the event and adds the Logbook entry as soon as it hears the record.

<!-- nav -->

---

Next: [Using the lock](using-the-lock.md) · [Back to the start of the guide](user-guide.md)
<!-- /nav -->

# The lock's settings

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

<details open>
<summary><b>The lock's settings</b> (this page)</summary>

*Choosing a door sensor, the Home Assistant auto-lock delay, your Apple Home pairing, cloud updates, phone notifications, account settings, and the Logbook and its names.*

- [Opening the settings](#opening-the-settings)
- [Door contact sensor](#door-contact-sensor)
- [Auto-lock (the Home Assistant auto-lock)](#auto-lock-the-home-assistant-auto-lock)
- [The hardware auto-lock](#the-hardware-auto-lock)
- [Apple Home](#apple-home)
- [Cloud Notifications](#cloud-notifications)
- [Phone notifications: the Paddock](#phone-notifications-the-paddock)
  - [Adding the Paddock](#adding-the-paddock)
  - [Adding a phone](#adding-a-phone)
  - [What the notification says, and when](#what-the-notification-says-and-when)
- [Account settings](#account-settings)
- [Logbook](#logbook)
  - [Deleting a Lock or Logbook subentry](#deleting-a-lock-or-logbook-subentry)
  - [Turn the Logbook on or off](#turn-the-logbook-on-or-off)
  - [Read names from your Lockly account](#read-names-from-your-lockly-account)
  - [Read the import result](#read-the-import-result)
  - [Type your own name for a person or credential](#type-your-own-name-for-a-person-or-credential)
  - [When an import replaces a name you entered](#when-an-import-replaces-a-name-you-entered)
  - [Where you'll see a new name](#where-youll-see-a-new-name)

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

## Opening the settings

1. Go to **Settings → Devices & services → Lockly GATTspeed**. Under your lock's card, Home Assistant shows two subentries, **Lock** and **Logbook**, each with its own gear.
2. Select the gear beside **Lock** to open your lock's settings.

The page title includes your lock’s name, for example **Front Door settings**. Under **When updates arrive**, you can see how soon a lock or unlock at the door shows up in Home Assistant. A short explanation is under each of the three columns.

Under **Where updates come from**, **Basic feed** covers lock and unlock commands you send from Home Assistant. To hear about a change made elsewhere, such as someone turning a key, GATTspeed needs another source, called a **feed**. The menu shows the choices for your lock and the current setting for each.

| Menu entry | When you'll see it |
|---|---|
| **Basic feed** | It’s always on. Selecting it returns you to the menu. |
| **Broadcast** | Only older-command locks show this page. Their Bluetooth broadcast is always on. |
| [**Door sensor**](#door-contact-sensor) | This entry is always available. The [Home Assistant auto-lock](#auto-lock-the-home-assistant-auto-lock) is set on the same page. |
| [**Cloud feed**](#cloud-notifications) | You'll see this once GATTspeed knows the lock's own Wi-Fi is set up. |
| [**Apple Home**](#apple-home) | You'll see this once GATTspeed knows your lock supports Apple Home pairing. It learns this on the first status read. |

On each settings page, select **How it works** for more detail. On **Door sensor** and **Cloud feed**, the picture changes as you change the setting.

If you’ve set up the lock’s own Wi-Fi in the Lockly app and **Cloud feed** is missing, [import names from Lockly](#read-names-from-your-lockly-account). The import also checks the lock’s Wi-Fi setup. If Lockly reports that Wi-Fi is set up, you’ll see **Cloud feed** next time you open the menu. GATTspeed also checks during setup and when you sign in again.

Changes to the lock’s settings take effect as soon as you save a page. Saving never drops the lock's Bluetooth connection, and it preserves the settings on the other pages. You don't need to restart or reload anything.

## Door contact sensor

The lock can't tell when someone opens the door by hand. If you have a separate sensor fitted to the door, you can use it as a **door contact**. Open **Door sensor** and choose your sensor in the **Door sensor** field. You can use any binary sensor with the device class *door*, *opening* or *garage door*. Its own state and history stay exactly as they are; GATTspeed only listens to it. To stop using the contact, clear the field and save.

You'll never see the lock's own door sensor in the list. A lock can report that it has a door sensor even when none is fitted, so its reading can't be trusted. GATTspeed always uses a sensor in Home Assistant to tell whether the door is open or shut.

On either lock family, a door contact lets you set up the Home Assistant auto-lock. It also qualifies your lock for the [Logbook](using-the-lock.md#the-logbook-sensor) and [Dispatch automations](automations.md). After an unlock, GATTspeed checks whether the hardware auto-lock has locked the door again. See *The hardware auto-lock* below.

On a **newer-command lock**, GATTspeed reads the lock’s history when you open the door, connecting if it needs to. It reads again as soon as you close the door unless the first read is still running. If the Home Assistant auto-lock is going to lock it, GATTspeed uses the confirmation of that command instead of making a separate read.

On an **older-command lock**, the lock’s Bluetooth broadcast tells GATTspeed when the bolt moves and how the lock was used. Opening or closing the door alone never starts a Bluetooth connection or a read. If you use the Home Assistant auto-lock, closing the door starts the delay you chose. After sending the lock command, GATTspeed requests the lock’s full activity log. This can fill in missing Logbook entries if GATTspeed missed a broadcast.

When Home Assistant starts or you choose a new contact, GATTspeed uses the contact’s current position as its starting point. If the position isn’t available yet, the first report of *open* counts as an opening. That prompts a history read on a newer-command lock only. A first report of *shut* starts neither a read nor the Home Assistant auto-lock.

If the contact stops answering, its state changes to *unknown* or *unavailable*. GATTspeed cancels any pending Home Assistant auto-lock because it can no longer tell whether the door is shut. You won’t see a notice.

When the contact comes back, GATTspeed checks the last position it knew. If the door was already shut, another report of *shut* does nothing. If it was open and the contact now reports *shut*, GATTspeed treats that as a closing. That can start the Home Assistant auto-lock on either family. On a newer-command lock, the same rules for reading the history apply as when the contact stays available.

Changes to the door contact take effect as soon as you save.

| Change | What happens |
|---|---|
| You add a contact where none was set. | GATTspeed stops its 30-second status checks. On a newer-command lock, it now reads the history when the door moves. |
| You remove the contact. | GATTspeed cancels any pending Home Assistant auto-lock and resumes checking the lock every 30 seconds while connected. On an older-command lock, GATTspeed usually disconnects before the first check. |
| You switch to another contact. | GATTspeed listens to the new contact. It keeps a pending Home Assistant auto-lock only if the new contact reports that the door is shut. |

Pairing a newer-command lock with Apple Home doesn’t change how GATTspeed uses the door contact.

## Auto-lock (the Home Assistant auto-lock)

The **Home Assistant auto-lock** lets you choose how long GATTspeed waits after the door contact reports that the door has shut. When the delay ends, GATTspeed checks whether the door still needs locking. This setting never unlocks the door. The **hardware auto-lock** has its own timer in the lock, which you set in the Lockly app.

Open **Door sensor** and choose a sensor to make the **Home Assistant auto-lock** field available. If you clear the sensor, GATTspeed keeps your delay and uses it again when you choose a sensor. The default is **Disabled**.

| Choice | When GATTspeed starts trying to lock |
|---|---|
| Disabled | GATTspeed never sends the command. |
| As soon as the door closes | GATTspeed starts as soon as the contact reports that the door has shut. |
| 5, 10, 15, 20, 30 or 45 seconds after the door closes | GATTspeed waits the number of seconds you chose. |
| 1 minute, 1 minute 30 seconds, 2 minutes, 3 minutes or 5 minutes after the door closes | GATTspeed waits for the full delay you chose. |

On an older-command lock, GATTspeed waits until the delay ends to connect over Bluetooth. Even if you choose **As soon as the door closes**, the connection takes time. On a Secure Plus Deadbolt, it added about 2 seconds before GATTspeed could send the command. The 10th to 90th percentile range was about 1 to 7 seconds.

Here's how the Home Assistant auto-lock works.

1. When the door closes, GATTspeed starts the delay. If the contact reports a new close, the delay starts again from that close.
2. If the door reopens during the delay, GATTspeed cancels the Home Assistant auto-lock. Any unlock also cancels it, including one you send from Home Assistant.
3. When the delay ends, GATTspeed skips the command if the door has reopened or the bolt is already locked, whether by hand, by the hardware auto-lock or by a command. It also skips the command if someone unlocked the door with the keypad, a key, the Lockly app or Apple Home after the door closed. On an older-command lock, a **Locked** reading more than 5 seconds old can’t rule out a missed unlock. GATTspeed checks again before deciding to skip the command.
4. If the door still needs locking, GATTspeed sends one lock command and checks the result. Each attempt has a 60-second limit. On an older-command lock, GATTspeed lets go as soon as the attempt finishes.

If the command fails, GATTspeed tries again. It retries if the lock is out of reach, refuses the command or doesn't answer. It also retries if the lock answers but the next read doesn't show it as locked.

GATTspeed waits 5 seconds after the first try ends. It doubles the wait each time, to 10 seconds, then 20 seconds and so on, up to 5120 seconds. The 11 waits after the first try add up to about 2 hours and 50 minutes. If the last timed try fails, GATTspeed times no further try and you won't see a notice, but the tries don't stop there.

Whenever no Bluetooth radio hears the lock for 3 seconds and one then hears it again, GATTspeed tries again at once, without waiting for the next timed try. These tries have their own spacing. They happen both before and after the last timed try, and they go on until one of the endings below.

GATTspeed stops retrying the Home Assistant auto-lock when any of these things happens.

- A reading from the last 5 seconds shows that the bolt is locked.
- The door opens.
- The door contact stops answering.
- Someone unlocks the door from Home Assistant, at the lock, in the Lockly app or in Apple Home.
- The door closes again and starts a new Home Assistant auto-lock.
- The lock accepts another lock command from Home Assistant first.
- The lock reports a jam. You'll see **Jammed** in Home Assistant, and GATTspeed makes no further tries after the jam. See [Using the lock](using-the-lock.md).
- The lock refuses its saved codes. See [Notices and troubleshooting](troubleshooting-and-limits.md#notices-and-troubleshooting).
- You set **Home Assistant auto-lock** to **Disabled**.

If you change the delay while GATTspeed is waiting, it counts the new delay from the time the door closed. If that much time has already passed, GATTspeed sends the lock command straight away.

You may see a warning on the **Door sensor** page. GATTspeed uses the hardware auto-lock delay it last read from the lock to decide which warning to show.

- If the hardware auto-lock is off, you'll see "The lock's own auto-lock is switched off. Turn it on in the Lockly app, with a delay longer than the one chosen here, so the door still locks if Home Assistant or the Bluetooth link is down."
- If the hardware auto-lock delay is the same as or shorter than your chosen delay, you'll see "The lock's own auto-lock is set to N seconds, which is not longer than the delay chosen here, so the lock will usually get there first and this setting will rarely be the one that acts. Raise it in the Lockly app." The number in place of N is the lock's delay.

You won't see a warning if you chose **Disabled** or if GATTspeed hasn't yet read the lock's settings since Home Assistant started.

We strongly advise you to set up the **hardware auto-lock** in the Lockly app as a fallback in case Home Assistant can't reach the lock.

In the Lockly app, **Automation** (*Auto-Detection Locking*) uses the lock’s own door sensor to tell when the door has closed. With **Auto lock**, the timer starts as soon as you unlock, even if you haven’t reached the door yet. Choose a longer delay than the one you set in Home Assistant so the Home Assistant auto-lock has time to work.

Home Assistant keeps your chosen delay across restarts. If Home Assistant restarts while GATTspeed is still waiting for that delay to end, GATTspeed loses the pending Home Assistant auto-lock. A door left shut and unlocked stays that way until it's opened and closed again or the hardware auto-lock locks it.

If Home Assistant restarts after the delay has ended and GATTspeed has started trying to lock the door, GATTspeed carries on with those tries, but only if the door is still shut, the contact answers, the delay is still set and the last read didn't show the bolt as locked. Otherwise, GATTspeed drops the remaining tries.

A lock paired with Apple Home announces each change in bolt position. If it announces that it just locked, GATTspeed stands the Home Assistant auto-lock down at once. This can happen if the hardware auto-lock locks the door first. If the next read doesn't confirm that the bolt is locked, GATTspeed puts the Home Assistant auto-lock back as it was.

If the lock is paired with an Apple Home hub, GATTspeed waits for the hub, so the lock command can arrive late. See *Apple Home* below.

You can choose the same delays on [newer-command locks and older-command locks](user-guide.md#a-supported-lock). On a newer-command lock, GATTspeed can reuse the Bluetooth connection it made when the door opened. On an older-command lock, it normally needs a new connection.

These times are for a newer-command lock with **As soon as the door closes** selected and Cloud Notifications on. Each time starts when the door closes. The ranges run from the 10th to the 90th percentile.

| What happened after the door closed | Range | Median |
|---|---|---|
| The lock answered and showed as locked. | 1.83 to 2.06 seconds | 1.95 seconds |
| The automation event went out. | 2.54 to 3.52 seconds | 2.76 seconds |
| The Logbook entry appeared. | 3.65 to 4.65 seconds | 3.81 seconds |

## The hardware auto-lock

You set the **hardware auto-lock** in the Lockly app. With **Auto lock** selected, the lock starts its own timer each time it unlocks. GATTspeed never sets the timer or sends its setting to the lock. It reads the lock to see whether it has relocked so that Home Assistant can show **Locked** again.

If you've chosen a door contact, GATTspeed waits until 3 seconds after the lock's own delay should have ended, then reads the lock's history. It reads up to 3 times, 15 seconds apart, and stops as soon as a read shows the bolt is locked. Another unlock starts the wait again. GATTspeed skips these reads if you've chosen **Automation** in the Lockly app, because the lock then has no timer. It also skips them if the hardware auto-lock is off or the lock has jammed.

If you haven't chosen a door contact, GATTspeed checks for a relock only after an unlock sent from Home Assistant. It starts 33 seconds after the unlock, checks every 30 seconds and ends 33 seconds after the lock's own delay. For a 120-second delay, the checks fall 33, 63, 93, 123 and 153 seconds after the unlock. GATTspeed stops at the first check that finds the bolt locked. It skips these checks if the hardware auto-lock is off or it hasn't yet read the delay. It also skips them if someone unlocked the door another way, such as by hand, with a code or fingerprint, or in the Lockly app.

These checks only read the lock. They never lock or unlock the door, and you won't see a notice. If the checks end without finding the bolt locked, Home Assistant continues to show the lock as unlocked.

## Apple Home

Open **Apple Home** to see whether your lock is **Not paired**, **Paired to Home Assistant** or **Paired to an Apple Home hub**. There’s no switch on this page. Pairing is optional.

If you choose to pair, we recommend Home Assistant’s **HomeKit Device** integration. It can read the encrypted broadcast without taking the lock’s Bluetooth connection. If you use **Apple Home Key**, keep the Apple Home hub pairing. Apple Home Key is unavailable with a direct pairing to Home Assistant. A hub can delay GATTspeed commands, including the Home Assistant auto-lock, while it uses the connection.

If the lock hasn't been heard yet, you'll see "This lock has not been heard yet. Open this page again in a minute." See [how GATTspeed uses the Apple Home broadcast](how-it-works.md#apple-home-broadcast).

Only newer-command locks can pair with Apple Home. If you have an older-command lock, you'll never see this page.

GATTspeed treats the lock as paired with Home Assistant as long as Home Assistant has a [HomeKit Device](how-it-works.md#apple-home-broadcast) entry for the lock that is neither ignored nor disabled. If you move the lock from HomeKit Device to an Apple Home hub, delete or disable that entry. Otherwise, GATTspeed continues to treat Home Assistant as the hub.

## Cloud Notifications

To receive **Cloud Notifications**, open **Cloud feed**, turn on **Receive cloud updates** and press **Submit**. The switch is off by default. You’ll see this page once GATTspeed knows you’ve set up the lock’s own Wi-Fi in the Lockly app.

GATTspeed receives updates from the Lockly Cloud Notification Server over the internet. Lock and unlock commands still go directly to your lock over Bluetooth. See [how Cloud Notifications work](how-it-works.md#cloud-notifications).

Turning on **Receive cloud updates** allows GATTspeed to keep your Lockly email address and session token in Home Assistant for this feed. You can leave [**Remember my Lockly sign-in**](#account-settings) off. If the feed needs a new session and you haven’t saved your sign-in, open **Sign in to resume Cloud Notifications** in **Repairs** and sign in once for the account.

If you see **Another lock on your Lockly account has the same name as this one**, GATTspeed can’t tell which lock a notification refers to. It can still update the lock state and check the lock’s own activity log to find out who used it.

Give each lock a different name in the Lockly app. In Home Assistant, open the **Logbook** gear beneath a running lock on that account, turn on **Import names from Lockly** and press **Submit**.

When you turn on Cloud Notifications and save, GATTspeed subscribes to your account's notifications. It also checks the lock's own notification settings once over Bluetooth. If you see a notice about those settings, see [the fix for "notification settings need a change"](troubleshooting-and-limits.md#the-fix-for-notification-settings-need-a-change).

When you turn off Cloud Notifications and save, GATTspeed stops listening for this lock and clears both of its Cloud Notifications notices. It asks Lockly to stop sending notifications for this lock. If no other lock on the account still uses Cloud Notifications, GATTspeed also removes its registration with Lockly. Its registration with Google's FCM server stays in place but is no longer used.

Everything else keeps working over Bluetooth. If the lock has no door contact, no Apple Home pairing and no Bluetooth broadcast of its history, turning off Cloud Notifications leaves it without a feed. Until it gets another feed, Dispatch stops sending events and phone notifications, and the Logbook receives no new entries. Existing entries are kept. See [which entities your lock has](using-the-lock.md#entities).

## Phone notifications: the Paddock

Dispatch can [start an automation](automations.md) and send a notification to your phone independently. You don’t need to create an automation to get phone notifications. When GATTspeed is still looking up a name, the notification can arrive later than the automation event. Both keep working with the Logbook off as long as the lock has a feed. Existing automations can still use [`lockly_gattspeed_event`](automations.md#the-event-lockly_gattspeed_event).

The phones live in the **Paddock**: one list of your home's phones, shared by all your locks. Each phone has its own rules: which locks, which methods, which people, and whether to notify it only when that phone is away.

### Adding the Paddock

You can add the Paddock once you have at least one lock. There is one Paddock per home. If you've already added it, **Add device** takes you straight to the lock setup steps.

1. Go to **Settings → Devices & services → Lockly GATTspeed**.
2. Select **Add device** at the top of the page.
3. In **Add to Lockly GATTspeed**, choose **Paddock: your home's phones, for notifications**.

### Adding a phone

1. Select **Add phone** at the top of the Lockly GATTspeed integration page or in the three-dot menu on the Paddock's card. The button at the top appears once you've added the Paddock.
2. On **Add a phone**, enter the phone's **Name**. That's the only field on this page.
3. Find the phone under the Paddock's card and select the gear beside its name to choose its notifications. The phone gets no notifications until you do.

To rename or delete a phone, use the three dots on its card.

Apart from **Name**, all the fields below are in the notification settings you open with the phone's gear.

| Field | What it does |
|---|---|
| **Name** | Enter the phone's name, for example "Mary's iPhone". Two phones can't share a name. You'll see this field only when you add a phone. |
| **Send notifications to** | A phone with the Home Assistant app. Leave this empty and the phone gets no notification. One phone's entity can't be used by another phone on the list. |
| **Locks** | Only the locks you tick notify this phone. With none ticked, nothing is sent. A new phone has none ticked, and a lock you add later isn't ticked either. |
| **Notify** | "Only when this phone is away" (the default) or "Always". |
| **This phone is home when** | An entity that tells whether this phone's owner is home: a person, a device tracker, a presence sensor, a toggle (`input_boolean`) or a switch. "Home" or "on" means home. If it can't be read, the notification is sent. You must choose one when Notify is "Only when this phone is away" and the phone has somewhere to send to. |
| **When the door is** | Locked, Unlocked, or both. At least one must be ticked. |
| **Only these methods** | Leave empty for every method. The methods are in the table below. |
| **Only these people** | Leave this empty for everyone. The chooser offers each name currently shown on your running locks once, including names you typed in **Logbook**. Choose **No name** for a use that names nobody, such as a turn of the thumbturn. You can also type a name that isn't offered. |

A phone gets a notification if you've ticked the lock and the direction. A jam or a record that moved no bolt always passes the direction check. If you've chosen methods or people, the method and name must also match their lists. An eligible [former name](#where-youll-see-a-new-name) can match the people list. With **Notify** set to "Always", the phone can be at home. Otherwise, its home entity must be something other than "home" or "on". GATTspeed checks these rules when it sends the notification, so your changes apply from the next notification without a reload.

If you turn off the Paddock with Home Assistant's **Disable**, no phone is notified, and nothing is removed.

**Example.** Mary's iPhone has Front Door and Back Door ticked, "Only when this phone is away" with `Mary home` as its home entity, Unlocked only, PIN pad and Fingerprint, and Sam and Anna. Sam unlocks the Front Door with the PIN pad while Mary is at work: Mary's iPhone gets "Front Door: Sam unlocked by PIN pad". When the Home Assistant auto-lock locks it two minutes later, nothing is sent. Nothing is sent for the Garage Door, which isn't ticked.

If you rename a person or credential in **Logbook**, the phone's saved list follows the change. If you rename it in the Lockly app, the list follows when GATTspeed reads the new name. See [what happens when two slots share a name](#where-youll-see-a-new-name).

| Method | When it applies |
|---|---|
| PIN pad | Someone enters a code on the keypad, or locks with a code. |
| OAC | Someone enters an offline access code (OAC). |
| Fingerprint | Someone uses a fingerprint. |
| RFID card | Someone uses a card. |
| eBadge | Someone uses an eBadge. |
| Face ID | The lock recognizes someone's face. |
| Multi-Tier Verification \* | Someone unlocks with more than one credential. |
| Twin Credential \* | Two people unlock together, each with a credential. |
| Duress \* | The lock records an unlock during a hostage alert. |
| Sub Admin \* | A sub admin unlocks for a regular or family user. |
| Alexa | Someone uses Alexa. |
| Google | Someone uses Google Assistant. |
| Lockly app | Someone uses the Lockly app or Lockly's web portal. |
| hand | Someone operates the thumbturn, a handle or a key by hand. |
| Exit Button \* | Someone presses an exit button wired to the lock. |
| touchscreen | Someone locks the door with the lock's touchscreen button or its Lockly logo button. |
| hardware | The lock locks itself using its own timer. |
| Home Key | Someone taps an Apple Home Key at the lock. |
| Home App | Someone sends a command from Apple's Home app. |
| Z-Wave \* | A Z-Wave controller locks or unlocks the door. |
| Home Assistant | GATTspeed sends a lock or unlock command from Home Assistant. |
| Auto lock | GATTspeed uses the Home Assistant auto-lock or retries a lock command after the first try failed. See [Using the lock](using-the-lock.md). |
| other | The lock records something else, such as a jam. |

\* These methods come from the Lockly app's own wording and haven't been seen on a lock yet. If you see one, please [report it](troubleshooting-and-limits.md#reporting-a-problem).

### What the notification says, and when

On your phone, the notification title is the lock's name. The text uses the same wording as a Logbook entry, for example "Mary unlocked by PIN pad", even when the Logbook is off. When the person's name is unknown, you'll see just the action, such as "unlocked by hand".

Dispatch works only if your lock has a door contact, Apple Home, Cloud Notifications that have reported a change, or a Bluetooth broadcast of the lock's history. A lock that can't send automation events can't notify phones either. See [how GATTspeed hears changes](how-it-works.md#how-home-assistant-hears-changes-the-feeds) and [which entities the lock has](using-the-lock.md#entities).

If someone uses the PIN pad, a fingerprint, Face ID, an RFID card, an eBadge, Alexa or Google, GATTspeed may hear about the change through Cloud Notifications before it knows who made it. Dispatch gives the automation event and the phone notification time to include the person's name. A few PIN pad and Fingerprint uses never wait, because the lock records no person for them: a lock pressed on the keypad, for example, or a guest's, staff member's or temporary user's code or fingerprint.

- As soon as Lockly's notification or the lock's history names the person, Dispatch sends any event or phone notification still waiting.
- If there's still no name after 0.5 seconds, GATTspeed reads the lock's history, connecting to the lock if it needs to.
- The automation event waits at most 4 seconds. If there's still no name, Dispatch sends the event without one.
- The phone notification waits up to 30 seconds for the name, so it can still tell you who used the lock.
- If GATTspeed gives up on the read or Lockly's notification arrives and names nobody, Dispatch ends both waits immediately and sends anything still waiting without a name.

For all other changes, Dispatch sends the event and phone notification straight away with whatever name the lock's record carries. This includes changes heard through the door sensor feed, the Apple Home broadcast or the Bluetooth broadcast, as well as commands sent from Home Assistant. The lock's state in Home Assistant never waits for a name.

If a phone's **Send notifications to** entity is no longer in Home Assistant, Dispatch skips it. If Dispatch can't send the notification, you'll see a warning in Home Assistant's log at most once a minute. The warning reads "*lock name*: the phone notification was not sent (…)" or "*lock name*: no chosen phone can be notified". The automation event still goes out as usual.

Dispatch sends no notifications while Home Assistant is shutting down.

## Account settings

Go to **Settings → Devices & services → Lockly GATTspeed**. You can open your account settings in either of these ways.

- Select the **Account settings** button at the top of the Lockly GATTspeed integration page. The button appears once you've added a lock. If you have more than one lock, or your only lock isn't running, Home Assistant first asks which lock you want. Choose any lock in the list. This choice doesn't select a Lockly account.
- Choose **Account settings** from the three-dot menu on a lock's card. Home Assistant skips the question about which lock.

If Home Assistant knows several Lockly accounts, GATTspeed shows **Choose a Lockly account**. Choose the account by its lock names in **Locks on the account**. You'll also see this page if you have one saved account and some locks with no saved account. Those locks appear under **Other Lockly account**.

On the **Lockly account sign-in** form, **Remember my Lockly sign-in** applies to all eligible installed locks on the selected account. To sign in again, enter your **Email address** and **Password**.

Turning Remember off clears the saved email and password hash used for automatic sign-in. Cloud Notifications keeps its own switch and can use the current session across a restart. While Cloud Notifications is on for an enabled lock on the account, GATTspeed keeps the session for it even after the session expires. The session’s token and email are cleared when Lockly refuses the session. Once the session has expired, they are also cleared when no enabled lock on the account has Cloud Notifications on. If an enabled feed needs a fresh session, open its **Repairs** notice and sign in once for the account. To turn Remember on again, enter the account’s email and password under **Account settings**.

## Logbook

The Logbook records lock activity in Home Assistant, like the **Log** tab in the Lockly app. Go to **Settings → Devices & services → Lockly GATTspeed**, expand your lock and select the gear beside **Logbook**. Here you can turn the Logbook on or off, [import names from Lockly](#read-names-from-your-lockly-account) or [enter your own](#type-your-own-name-for-a-person-or-credential).

If your form shows **Logbook** and **Sync names from Lockly**, these are the **Enable Logbook** and **Import names from Lockly** switches described below. On an older-command lock, **Account holder** is the **Lockly admin** field.

A Logbook entry tells you when the door locked or unlocked and how it happened. On a newer-command lock, it can name the person. On an older-command lock, it can name the PIN, fingerprint, eBadge or RFID card. A slot is a numbered place for a person or credential on the lock. If the lock identifies the slot but supplies no name, you may see its number instead. You can read the entries on the Logbook device's page or on Home Assistant's Activity screen. You can also [show the Logbook on a dashboard](using-the-lock.md#show-the-logbook-on-a-dashboard).
<!-- CHECK: Per-feed timing for the Logbook settings page is unsettled. -->

### Deleting a Lock or Logbook subentry

Deleting the **Lock** or **Logbook** subentry doesn't remove the lock. The lock's card stays in Home Assistant.

- If you delete **Lock**, the lock device and all its entities disappear, including the lock entity, **Battery** and the **Report Log** switch. If you have a Logbook device, it loses its link to the lock until the subentry comes back.
- If you delete **Logbook**, the Logbook device and its sensor disappear too. If the subentry was empty, only the subentry disappears.

GATTspeed puts the subentry back the next time it sets up the lock. That happens when you choose **Reload** from the three-dot menu on the lock's card or restart Home Assistant. Your device and entity names, areas and entity IDs stay as they were.

The Logbook device and sensor come back only when the lock's Logbook is on and the lock has a feed. Until then, the **Logbook** subentry stays empty.

To [remove the lock](install-and-setup.md#removing-a-lock), choose **Delete** from the three-dot menu on the lock's card.

### Turn the Logbook on or off

**Enable Logbook** is on by default. To change it for this lock, leave **Import names from Lockly** off and press **Submit**.

GATTspeed needs a [feed](how-it-works.md#how-home-assistant-hears-changes-the-feeds) for Logbook entries and Dispatch. Choosing a door sensor counts on both lock families. On an older-command lock, the Bluetooth broadcast supplies the activity.

Your lock also qualifies if it’s paired with Apple Home or GATTspeed has heard a readable Bluetooth broadcast record since startup. The cloud feed counts once it’s running and GATTspeed has received a lock status push that changed the bolt position shown in Home Assistant.

With the Logbook off, GATTspeed keeps your saved names and the entries already written. It stops writing new entries. If an entry was waiting for a name, GATTspeed skips it if the switch is off when the entry would be written. If the Logbook sensor already exists, it becomes unavailable and keeps its most recent record. If it doesn't exist yet, GATTspeed won't create it while the switch is off. When you turn the Logbook on again, entries resume with the next qualifying record. GATTspeed skips records it already processed while the switch was off.

Phone notifications, the automation event and **Last operator** keep working with their usual source and filters. An automation watching the Logbook sensor can see its availability change, but stops getting new records while the Logbook is off.

If you see only the **Enable Logbook** switch, you can still change it and press **Submit**. You can edit or import names once the lock is running and its names have loaded.

### Read names from your Lockly account

**Import names from Lockly** is a one-time import for all locks on your account. GATTspeed reads the names and labels you see under **Access** in the Lockly app. Repeat the import after you add, remove or rename a person or credential in the app. [New or changed names can replace your edits](#when-an-import-replaces-a-name-you-entered).

1. Open the **Logbook** gear beneath any running lock on the account. Turn on **Import names from Lockly** and press **Submit**.
2. If you see **Sign in to Lockly for names**, enter your **Email address** and **Password** and press **Submit**. GATTspeed skips this step if it can use your existing sign-in.
3. After a successful import, the page shows the results and **Import names from Lockly** is off again. Any names you edited on the form are already saved.
4. If you also changed **Enable Logbook**, press **Submit** again with **Import names from Lockly** off. Closing the page before that second press leaves the previous Logbook setting in effect.

On newer-command locks, GATTspeed reads people’s names. On older-command locks, it reads the labels for PINs, fingerprints, eBadges and RFID cards.

GATTspeed checks the account’s lock list and updates running locks in Home Assistant that belong to this account or have no account assigned yet. It skips locks assigned to another account. If a lock isn’t running, repeat the import once it starts. If the lock you opened is missing from the account’s list, GATTspeed imports no names for any lock.

GATTspeed uses the shared sign-in token when it can. If Lockly refuses the token, GATTspeed uses a saved sign-in to renew it and try the read once more. If it can’t renew the token, it asks you to sign in. To sign in, it encrypts both your email address and your password hash and sends them to Lockly. It uses your email address to request the lock list, and the lock's identifier and your account's user ID to request each list of people.

After a successful sign-in and import, GATTspeed applies the account’s [Remember setting](#account-settings) and shares the session with eligible installed locks. This includes listed locks with no previous account association. A successful sign-in clears the account’s sign-in notice.

The import also refreshes Wi-Fi information, checks for duplicate lock names and copies each eligible lock's name from the Lockly app, even if its names list then gives an error. Its card and its lock and Logbook devices, where they exist, follow the app name unless you gave them a name in Home Assistant. Entity IDs stay the same. GATTspeed also copies the lock's app name during setup and when you sign in again.

Importing names leaves the lock’s Bluetooth connection and codes unchanged. It sends no command to the lock and requires no reload. If you entered a new sign-in and Cloud Notifications are enabled, GATTspeed may separately check the lock's notification settings over Bluetooth. If the lock refuses its codes, see [Notices and troubleshooting](troubleshooting-and-limits.md#notices-and-troubleshooting).

<a name="read-the-sync-result"></a>

### Read the import result

The result counts people or credentials for the lock you opened. If your form uses **Sync names from Lockly**, look for **Read from Lockly** above the switches. Here are two example summaries.

- The list for this lock includes **2 people**.
- The list for this lock includes **6 PINs, 1 fingerprint, 2 eBadges and 0 RFID cards**.

The counts include names that stayed the same. If you edited a field and requested an import on the same form, GATTspeed imports first and then saves your edit. [An earlier edit can be replaced](#when-an-import-replaces-a-name-you-entered) if the Lockly app supplies a new or changed name for that slot.

A readable but empty list of people can show zero even though your saved names are still there. For an empty credential list, the result shows any counts already stored.

For other locks on the account, look for the locks GATTspeed updated or skipped. On forms that use **Sync names from Lockly**, these appear under **Also updated** or **Not updated**. Here’s what the results mean for a lock called Back Door.

| Example result | What it means |
|---|---|
| GATTspeed also imported names and labels for Back Door. | You don’t need to repeat the import for this lock. |
| GATTspeed received no names or labels for Back Door. | GATTspeed keeps the names already saved for this lock. |
| GATTspeed couldn’t import names and labels for Back Door because of an error. | The import failed for this lock. Some details, such as the lock’s name in the app, may already have changed. |
| GATTspeed skipped Back Door because it isn’t running. | Repeat the import once this lock is running. |

Starting another import clears the previous result. If GATTspeed can't read the list it needs for the lock you opened, you'll see an error on the form. The names and account information for other locks can still update. On an older-command lock, the credential import can succeed even if the people list is unreadable. On a newer-command lock, credential labels may have been refreshed even if the people list failed. If an import with a saved sign-in fails, the Logbook form keeps what you typed unless you need to sign in again.

| Message | What it means |
|---|---|
| "Lockly no longer accepts the sign-in stored for this lock. Sign in again below." | GATTspeed removes the refused sign-in and opens the sign-in form. |
| "Lockly did not accept that email address and password." | Lockly refused the sign-in you entered. |
| "Could not reach the Lockly service. Check your internet connection and try again." | The connection or the request to Lockly failed. |
| "The lock is not running in Home Assistant right now, so there is nowhere to save the names. Try again once it has started." | The lock stopped running while you had the form open. |
| "That account signed in, but this lock is not on it." | The account's list doesn't include the lock you opened. |
| "That account signed in, but Lockly did not return the list of people for this lock. Try again later." | GATTspeed couldn't read the people list shown on the people form. |
| "That account signed in, but Lockly did not return the names of this lock's PINs, fingerprints, eBadges and RFID cards. Try again later." | GATTspeed couldn't read the credential labels shown on the credential form. |
| "This build cannot sign in to Lockly: it was packaged without the keys that needs. Setup cannot continue." | You can open **Logbook** on a running lock with this build, but trying to import names gives this error. |

### Type your own name for a person or credential

Leave **Import names from Lockly** off, enter the names or labels you want and press **Submit**. You can do this without signing in. Your edits stay in Home Assistant and apply to new Logbook entries, phone notifications and automations. Earlier entries keep their original names.

On a **newer-command lock**, look under **Names** for the person you want to rename.

On an **older-command lock**, **Lockly admin** refers to the person listed as **Admin** in the Lockly app, even if you signed in to GATTspeed as a **Sub Admin**. This name applies to both person 0 and the admin PIN in slot 0. You can give each of the other **PINs**, **Fingerprints**, **eBadges** and **RFID cards** its own label.

Before the first status read, you'll see the people layout unless GATTspeed already has saved credential labels. GATTspeed uses the same information to choose the sign-in wording and which list to import for each lock.

You'll find boxes for people or slots listed by Lockly, named here or identified in a lock record. This lets you name an unnamed slot after someone uses it, even before an import. An action with no identifying slot adds no box. GATTspeed's own commands, automatic locks, records that didn't move the bolt and one-time PINs on an older-command lock don't add boxes either.

Each section shows its boxes in slot-number order. You'll see at most 32 people, 64 PINs, 32 fingerprints, 32 eBadges and 32 RFID cards. A section with more than its limit tells you how many it shows. Empty sections are hidden.

Each box starts with the name you see in Home Assistant, or is blank if there's no name. Below it you can see what Lockly calls that slot, for example "Lockly: Sam" or "Lockly: Sam · changed here". If Lockly has no name, the help can still say "No name in Lockly. Seen in the Logbook." after you've named the slot yourself.

To go back to Lockly's name, empty the box or type the Lockly name shown below it and press **Submit**. For a person, GATTspeed shows Lockly's first name if it has one, otherwise the last name. For a credential, it shows Lockly's label. If Lockly has no name for that slot, the box goes blank.
<!-- CHECK: How Home Assistant submits a cleared box depends on the frontend and is unsettled. -->

You can give several slots the same name. GATTspeed trims spaces from both ends and saves only the boxes you changed. If you edit a box and request an import on the same **Submit**, GATTspeed imports first, then applies your edit to the refreshed list if the import succeeds. An untouched box doesn't put back the name it showed before the import.

<a name="which-name-wins-on-a-sync"></a>

### When an import replaces a name you entered

GATTspeed compares each name it reads from Lockly with the one it last read for that slot. If they're the same, the name you typed stays. If Lockly changes the name or lists the slot for the first time, GATTspeed clears the name you typed and shows Lockly's name. It compares both parts of a person's name, so even a change to the last name counts when the first name on screen looks the same.

Suppose PIN 3 is called *Sam* in the Lockly app. You change it to *Guest* in Home Assistant. If the next import still finds *Sam*, you’ll keep seeing *Guest*. If you rename PIN 3 to *Visitor* in the Lockly app, the next import replaces *Guest* with *Visitor*. To use the name already imported from Lockly, clear the field and press **Submit**.

If Lockly returns a usable list that omits a previously listed slot, GATTspeed drops that slot's Lockly name, the name you typed and its former names. A slot seen in a record can still have a blank box. If you've named a slot seen in a record and Lockly has never listed it, your name stays until Lockly lists it. Reusing a slot with exactly the same Lockly name between reads can also leave your typed name in place.

If an entire list has no usable names, or GATTspeed can't read it, GATTspeed keeps that list's saved names and edits. The other list can still update. The same rules apply when GATTspeed reads names during setup or when you sign in again.

### Where you'll see a new name

A name you enter or import appears in new Logbook entries and phone notifications. It’s also available under **Who** in [**Lockly Dispatch Automation**](automations.md), in **Last operator**, in the Paddock’s **Only these people** list and in the lock entity’s record attributes. In a template, use `trigger.user` with **Lockly Dispatch Automation** or `trigger.event.data.user` if you listen for `lockly_gattspeed_event`.

Entries already written keep their wording. The Logbook sensor keeps the record it already showed until the next qualifying record. The state and record attributes of **Last operator** keep what its last event supplied until the next event.

To see a new name in a Logbook entry, use the matching credential or have the person use the lock in a way that identifies them. If you press the lock button in Home Assistant, GATTspeed uses the Home Assistant person who pressed it when known. Depending on the command, the entry can also be unnamed or use the wording for the Home Assistant auto-lock.

For hand use and Auto Unlock, GATTspeed checks the phone against the names currently shown and may fall back to the phone name. For Lockly's own notification, it matches the text against Lockly's names and can then show the name you gave the matching slot.

If you saved a **Who** filter in an automation, you can leave the old name in it. GATTspeed remembers up to ten distinct former names per person or slot, keeping the most recent ones. On each new record, the old name still matches while GATTspeed remembers it and no person or credential on a running lock currently shows that name. See [how automations match names and slots](automations.md#the-event-lockly_gattspeed_event).

Each phone has one **Only these people** list for all its selected locks. When one shown name changes to another, GATTspeed replaces the old name on any saved phone list that used it, even if the Paddock isn't running. If another slot on a running lock still shows the old name, the list normally keeps both. If two names swap in the same import, each follows its own slot and the list includes each name only once.

Naming a previously unnamed slot, removing a slot or clearing its only name leaves no pair of names to replace on a phone's list. The phone filter can also match an eligible former name under the same rules as **Who**.

<!-- nav -->

---

Next: [Automations and several locks](automations.md) · [Back to the start of the guide](user-guide.md)
<!-- /nav -->

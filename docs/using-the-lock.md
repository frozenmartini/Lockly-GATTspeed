# Using the lock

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

<details open>
<summary><b>Using the lock</b> (this page)</summary>

*Locking and unlocking the door, what the lock entity and other entities show, when GATTspeed retries a command and what the messages and Jammed state mean.*

- [Lock and unlock](#lock-and-unlock)
- [What the lock entity shows](#what-the-lock-entity-shows)
- [How long a command takes](#how-long-a-command-takes)
  - [How soon the event and the Logbook entry follow](#how-soon-the-event-and-the-logbook-entry-follow)
- [When a lock does not succeed](#when-a-lock-does-not-succeed)
- [When an unlock does not succeed](#when-an-unlock-does-not-succeed)
- [Older-command locks: a refused one-time value](#older-command-locks-a-refused-one-time-value)
- [Messages](#messages)
- [Jammed](#jammed)
- [Entities](#entities)
  - [The list](#the-list)
  - [The lock](#the-lock)
  - [Link](#link)
  - [Battery](#battery)
  - [Radio](#radio)
  - [Report Log](#report-log)
  - [The Logbook sensor](#the-logbook-sensor)
  - [Show the Logbook on a dashboard](#show-the-logbook-on-a-dashboard)
  - [When an entity is unavailable](#when-an-entity-is-unavailable)
  - [The device page](#the-device-page)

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

You can lock or unlock your door from a dashboard, the Home Assistant app, an automation or a script. You can also use a voice assistant connected through Home Assistant Cloud, or Apple Home through Home Assistant's HomeKit Bridge. All of these use the same lock entity. Lockly GATTspeed sends each command directly from Home Assistant to your lock over Bluetooth, without going through Lockly's servers.

This page explains what you'll see on the lock entity when you press Lock or Unlock, what happens if the command fails, what each message means and how to tell when the bolt has jammed.

## Lock and unlock

Choose **Lock** or **Unlock** on the lock entity. These are its only actions. There's no Open action, and you don't need to enter a code.

When you press **Lock** or **Unlock**, here's what happens.

1. If GATTspeed needs a [Bluetooth connection to the lock](how-it-works.md#how-your-lock-works-with-home-assistant), it has up to **60 seconds** from your press to connect. If a connection attempt fails, it tries again 1 second later.
2. On each new connection to an [older-command lock](how-it-works.md#older-command-locks) other than the Vision Elite, GATTspeed first reads the lock to get the one-time value it needs to send a command.
3. GATTspeed sends the command **once**. The lock answers whether it accepted the command.
4. As soon as the lock accepts, the entity shows Locked or Unlocked and your press finishes. The bolt may still be moving. GATTspeed then checks the record in the lock's own log to confirm where the bolt went, as described under [What the lock entity shows](#what-the-lock-entity-shows).

GATTspeed treats a command as a person's press in these cases.

- You use a dashboard or the Home Assistant app while signed in, or you make a call with your user token.
- You use Apple Home through Home Assistant's HomeKit Bridge or a voice assistant through Home Assistant Cloud.
- You start a script that sends the command.

GATTspeed treats a command from an automation or a script that nobody started as an automation's command. The same applies to anything Home Assistant can't trace to a person, such as a command from another integration. It also treats a retry of a lock command as an automation command. The same goes for the [Home Assistant auto-lock](settings.md#auto-lock-the-home-assistant-auto-lock). The Home Assistant auto-lock locks the door after your door contact, the separate sensor you use with Home Assistant, reports that the door is shut.

The difference matters in three ways.

Only one command can wait for a connection at a time. Your press replaces any waiting command. A newer automation command replaces an older automation command. If an automation sends a command while your press is waiting, your press keeps its place. The automation action finishes immediately without an error, and GATTspeed sends nothing for it. The Home Assistant auto-lock waits behind both kinds of command and replaces neither.

If GATTspeed has just sent a lock and is still confirming it, a second lock finishes without an error and GATTspeed sends nothing. The same applies to two unlocks in a row, whoever sent either command.

If a signed-in person presses Lock or Unlock, the [Logbook](#the-logbook-sensor) uses their Home Assistant name, as in "Mary locked by Home Assistant". Otherwise the Logbook entry reads "locked by Home Assistant" without a name. This includes commands from Apple Home and voice assistants, even though they count as a person's press. See [the fields in the `lockly_gattspeed_event` automation event](automations.md#the-event-lockly_gattspeed_event).

## What the lock entity shows

| State | When you'll see it |
|---|---|
| **Locking / Unlocking** | If GATTspeed needs to connect, the state changes as soon as you press, so you can see that your press registered. If it's already connected, the state changes when GATTspeed sends the command. The entity shows Unlocking through every unlock attempt and the waits in between. If GATTspeed never sends a command, the previous state returns. For the Home Assistant auto-lock, Locking appears only when GATTspeed sends the command. |
| **Locked / Unlocked** | As soon as the lock accepts a command, the entity shows the state you asked for. At other times it shows what GATTspeed last read or heard from the lock. |
| **Jammed** | The last attempt to lock the door didn't lock the bolt. See *Jammed* below. |

You can use the lock entity even when GATTspeed has let go of the lock. It's normal for the [Link sensor to show off](#link). The lock entity is unavailable only while GATTspeed is stopping or reloading the lock, or while the lock's entry hasn't loaded. For example, GATTspeed may have been unable to reach the lock when Home Assistant started. See [Notices and troubleshooting](troubleshooting-and-limits.md#notices-and-troubleshooting).

When the lock accepts your command, the entity shows the state you asked for. To confirm that the bolt got there, GATTspeed reads the lock's own log 1 second after the lock accepts. It looks for the record of your command and uses it to set the state you see. If the record hasn't appeared yet, GATTspeed reads again 1 second later, up to 5 reads in all. If the connection drops, GATTspeed tries to reconnect for up to 40 seconds so it can finish the reads.

With [Cloud Notifications](how-it-works.md#cloud-notifications) on, the lock status push often confirms the command first. If the bolt went where you asked, the entity keeps showing the same state. If someone moved it between your command and the read, the newer record takes precedence. For example, you may see Unlocked if someone used face unlock just after you locked the door.

If those reads finish without finding the record, the lock entity's `command_unconfirmed` attribute turns `true`. The entity keeps showing the state you asked for until a read or a lock status push shows where the bolt is. There's no timer that changes the state back.

GATTspeed checks the log again at 1, 3, 5, 10 and 15 seconds, stopping as soon as a read gets an answer. These checks only read the lock. GATTspeed never sends an accepted unlock again. If the lock accepted a lock command and GATTspeed couldn't confirm it, GATTspeed retries it as described under *When a lock does not succeed*.

If GATTspeed sent the command and got no readable answer, `command_unconfirmed` also turns `true`. In this case the entity returns to its previous state. The attribute stays `true` until a later read confirms the command or GATTspeed sends the next command. Reading the bolt position alone doesn't clear it. **If you see this attribute set to true, look at the door.**

A **feed** is how Home Assistant hears about a change it didn't make. If GATTspeed hears a change in the lock's [Apple Home broadcast or Bluetooth broadcast](how-it-works.md#how-home-assistant-hears-changes-the-feeds) before it reads the lock, you'll see the usual Locked or Unlocked state straight away. There's no separate mark on the entity. A read then confirms or corrects the state.

If GATTspeed is retrying a lock command, an older-command lock's Bluetooth broadcast alone won't end the retries. GATTspeed needs a read to confirm that the bolt is locked.

After an unlock, the lock's own timer, the **hardware auto-lock**, can lock the door again. You'll see Locked once GATTspeed reads the lock or hears the change through a [feed](how-it-works.md#how-home-assistant-hears-changes-the-feeds). While watching for the door to relock, GATTspeed only reads the lock. It sends no command, and you won't see a notice if it misses the relock. See [how GATTspeed watches for the hardware auto-lock](settings.md#the-hardware-auto-lock) with or without a door contact.

## How long a command takes

The table shows how long it took from the command until the lock accepted it. That's when the lock entity showed the new state.

| Lock | Command | 10th to 90th percentile | Median |
|---|---|---|---|
| Newer-command lock | A person's press | 1.8 to 3.0 seconds | 2.5 seconds |
| Older-command lock | A person's press or the Home Assistant auto-lock | 2.2 to 7.4 seconds | 3.6 seconds |

They include presses that needed a connection first. The first command on a new connection takes longer because GATTspeed has to connect. On an older-command lock, it also has to read the one-time value first.

GATTspeed starts checking for confirmation 1 second after the lock accepts. The [next table](#how-soon-the-event-and-the-logbook-entry-follow) shows when the automation event and Logbook entry appeared.

### How soon the event and the Logbook entry follow

Each time below starts at the press and includes the time GATTspeed took to connect if it needed to. The ranges run from the 10th to the 90th percentile. With Cloud Notifications on, the lock status push confirms each command. With Cloud Notifications off, the event waits for GATTspeed to read the lock.

| Lock and command | Lock state (when the lock answers) | Event | Logbook entry |
|---|---|---|---|
| Newer-command lock, when a person pressed Lock or Unlock | 1.8 to 3.0 seconds (median 2.5 seconds) | 2.6 to 4.1 seconds (median 3.3 seconds) | 3.6 to 5.9 seconds (median 4.7 seconds) |
| Newer-command lock, when the Home Assistant auto-lock ran as the door closed with no delay | 1.8 to 2.1 seconds (median 1.95 seconds) | 2.5 to 3.5 seconds (median 2.8 seconds) | 3.65 to 4.65 seconds (median 3.8 seconds) |
| Older-command lock, for a person's command or the Home Assistant auto-lock | 2.2 to 7.4 seconds (median 3.6 seconds) | The event and the Logbook entry both appear when GATTspeed reads the record. | 4.5 to 10.0 seconds (median 5.7 seconds) |

## When a lock does not succeed

If your first attempt to lock the door doesn't succeed, your press finishes without an error and GATTspeed keeps trying in the background. The same happens when an automation tries to lock the door. GATTspeed retries on a schedule for about 2 hours 50 minutes, then whenever it hears the lock again. It keeps trying until the door locks or one of the conditions below ends the retries.

GATTspeed retries if the lock answers no, if it can't send the command within 60 seconds, or if it gets no readable answer. It also retries if the lock accepts the command but GATTspeed can't confirm it.

Check the lock entity to see whether the door is locked. Both your press and an automation's lock action can finish without an error after an unsuccessful first try. If GATTspeed can't reach the lock, that first try can take about 60 seconds while it waits for a connection.

If the lock answered no, GATTspeed got no readable answer or it sent nothing, the entity returns to its previous state. If the lock accepted the command but GATTspeed couldn't confirm it, the entity keeps showing Locked with `command_unconfirmed` set to true until a read shows where the bolt is.

In either case, you'll see the `lock_retry` attribute. It includes `id`, the UTC time in `since`, the try running or due next in `round`, and the person who pressed Lock in `by`. For an automation, the name is empty.

When the lock accepts a later try, you'll see a Logbook entry such as **"Mary locked by Home Assistant after 4 tries"**. The count includes the first press. If an automation started it, the Logbook entry has no name.

After your press, GATTspeed makes 11 timed tries. Each wait starts when the previous try ends. Each try waits up to 60 seconds for a connection and sends only one lock command. None sends an unlock.

| Try after your press | Wait after the previous try |
|---|---|
| 1 | 5 seconds |
| 2 | 10 seconds |
| 3 | 20 seconds |
| 4 | 40 seconds |
| 5 | 1 minute 20 seconds |
| 6 | 2 minutes 40 seconds |
| 7 | 5 minutes 20 seconds |
| 8 | 10 minutes 40 seconds |
| 9 | 21 minutes 20 seconds |
| 10 | 42 minutes 40 seconds |
| 11 | 1 hour 25 minutes 20 seconds |

The waits add up to about 2 hours 50 minutes. The [Home Assistant auto-lock](settings.md#auto-lock-the-home-assistant-auto-lock) uses the same waits.

If GATTspeed hears the lock again after 3 seconds of silence, it makes the next try straight away. This can happen after another device has been connected to the lock. These extra tries have their own, slower spacing and continue after the last timed try. You won't see a notice after the last timed try. The `lock_retry` attribute stays until one of the following conditions ends the retries.

GATTspeed stops trying to lock the door if any of the following happens.

- A read no more than 5 seconds old shows the bolt is locked.
- An Apple Home broadcast shows that the bolt moved in either direction.
- Anyone unlocks the door, whether from Home Assistant or another way, such as the keypad, a key, the Lockly app or Apple Home. A lock status push that says the bolt is unlocked also ends the retries.
- The lock accepts another lock command from Home Assistant before this one.
- You press Lock again, which starts a new set of tries, or the door closes and the Home Assistant auto-lock takes over.
- You have a door contact set and the door opens or the contact becomes unavailable.
- The lock jams, as described under *Jammed*.
- The lock refuses its codes and you see a request to sign in again.

Turning off the Home Assistant auto-lock doesn't stop these tries. Without a door contact, the door itself is never a reason to stop. If the Home Assistant auto-lock is already waiting to try, your press joins it and the two share one set of retries.

GATTspeed saves the retries so they can continue when Home Assistant restarts. They stop if the first read finds the bolt locked or, if you've set a door contact, the door is no longer shut. If a try fell due while Home Assistant was down, GATTspeed makes it as soon as Home Assistant starts again.

Some failures end the lock attempt immediately. If the lock gives a refusal that GATTspeed treats as final, or if a refusal asks you to sign in again, you see the corresponding message under *Messages*. If the bolt jams, you see Jammed on the entity and get no message.

You'll also get the failure message without a retry if your door contact shows that the door isn't shut or if a read a moment ago showed the bolt was already locked.

## When an unlock does not succeed

If an unlock doesn't succeed, GATTspeed tries again for up to 60 seconds from your press. You'll get a message if it still can't unlock the door. The limit is short because a late unlock, when nobody is at the door, leaves the door unlocked.

- If the lock answers no or GATTspeed can't send the command, it tries again after 1 second, then 2 seconds, then 4 seconds, then every 8 seconds. Each wait starts when the previous try ends. GATTspeed skips a wait that would take it past 60 seconds. If the lock answers no immediately every time, there's time for about ten tries. In practice, each try takes time, so there are usually fewer.
- If GATTspeed sent the command and got no readable answer, it reads the bolt first. If the bolt is unlocked, your press succeeded and finishes without an error. If it's still locked, GATTspeed tries again after the next wait. If the read also gets no answer, GATTspeed stops and you see a message because it can't tell whether the bolt moved.
- If GATTspeed can't connect to the lock within the first 60 seconds, you see "The lock could not be reached…". GATTspeed hasn't sent a command.

Retries end without an error in any of these cases.

- A read, a lock status push, a record in the lock's log or an Apple Home broadcast shows that the bolt is unlocked.
- GATTspeed sends any newer command to the lock.
- GATTspeed sends a lock command after your unlock press. It never sends your earlier unlock over that later lock command.
- A newer press is waiting. For a person's unlock, another person's press must be waiting. For an automation's unlock, any waiting command ends the retries.

If a newer press arrives during a wait, GATTspeed picks it up when the wait ends, at most 8 seconds later. It sends nothing in the meantime.

If the 60 seconds run out, you see "The lock could not be unlocked within 60 s after N tries…". You'll also get a message if the lock gives a refusal that GATTspeed treats as final or if the refusal asks you to sign in again.

An unlock never ends in Jammed. If the lock says it couldn't unlock, GATTspeed treats that answer as a no and tries again.

## Older-command locks: a refused one-time value

An older-command lock can refuse a command if its one-time value is no longer valid. GATTspeed then reads the lock for a fresh value and immediately sends the command again. It does this only once, without showing you a message.

If the lock refuses that second command, an unlock stops with "The lock refused the command and the bolt did not move…". For a lock command, GATTspeed keeps trying in the background as described above. This refusal never asks you to sign in.

## Messages

If you're using a dashboard, you'll see the failure message where you pressed Lock or Unlock. If an automation sent the command, the action fails and you can read the message in the automation's trace. Whether the rest of the automation still runs is up to Home Assistant.

Each message below ends with a colon followed by a detail about what happened.

| Message | What it means | What to do |
|---|---|---|
| **The lock could not be reached, so the command was not sent:** | GATTspeed couldn't connect within 60 seconds of your press. Nothing reached the lock and the door didn't move. The lock may be out of range of every radio (the Bluetooth adapter or ESPHome Bluetooth proxy GATTspeed uses to reach it). The Lockly app on a phone, an Apple Home hub or another Home Assistant installation may already hold the lock's [only connection](how-it-works.md#one-connection-at-a-time). You'll see this message for an unlock. For a lock, GATTspeed usually keeps trying in the background. | [Check the range and what else may be connected](troubleshooting-and-limits.md#cannot-connect), then try again. |
| **The lock refused the command and the bolt did not move:** | The lock answered no and the bolt didn't move. The lock's welcome mode can cause this. On an older-command lock, you'll also see this message if it refuses the one-time value twice in a row. When you see this message, GATTspeed has stopped retrying. | Check the lock in the Lockly app, then try again. |
| **The lock refused the command, so it did not run:** | The lock refused the codes GATTspeed sent, and you see a request to sign in again. This happens on the third "wrong password" refusal within an hour. | [Sign in to Lockly again for this lock](troubleshooting-and-limits.md#signing-in-again-re-authentication). |
| **The lock could not be unlocked within 60 s after N tries:** | GATTspeed tried for 60 seconds. The message includes the count, such as "1 try" or "5 tries". The detail tells you why the last try failed. | Check the lock's state and read the reason in the detail. |
| **The command failed, so the bolt's position may be unknown:** | Usually GATTspeed sent the command and got no readable answer, so the bolt may or may not have moved. The `command_unconfirmed` attribute turns `true`, and GATTspeed reads the log a few more times to find out. The details below also cover rarer failures. | Look at the door. |
| **The command could not be built for this lock model and was not sent:** | GATTspeed couldn't put the command together for your model, so it sent nothing. | [Send a problem report](troubleshooting-and-limits.md#reporting-a-problem). |

The detail after the colon tells you more about that particular attempt.

| Detail | What it means |
|---|---|
| `Front Door could not be reached within 60 s -- nothing was sent` | GATTspeed couldn't connect within 60 seconds of your press. The detail starts with your lock's name. |
| `the write failed before the frame left; nothing was sent` | The connection dropped while GATTspeed was sending the command. Nothing reached the lock. |
| `Front Door did not answer the status read the command needs first; nothing was sent` | The older-command lock didn't answer when GATTspeed asked for its one-time value. |
| `Front Door is stopping; nothing was sent` or `the link is stopping; nothing more was sent` | Home Assistant was stopping or reloading the lock. |
| `the lock refused the command (welcome mode is the known cause)` | The lock answered no. The refusal message in the table above explains what to check. |
| `the lock refused the frame: the one-time value from its last status was not accepted, or the master code is wrong; the bolt did not move` | The older-command lock refused the one-time value twice in a row. |
| `wrong password`, `unknown command`, `master code error` | The lock refused the codes GATTspeed sent. A single "wrong password" or "unknown command" refusal shows nothing more. On the second within an hour, GATTspeed fetches the codes again using your saved Lockly sign-in. A third "wrong password" within the hour asks you to sign in again. A third "unknown command" shows a [notice in Home Assistant](troubleshooting-and-limits.md#notices-and-troubleshooting). With "master code error", GATTspeed never fetches the codes and you never see a notice or sign-in request. |
| `no acknowledgement from the lock; the outcome is unknown` | GATTspeed sent the command, but either 8 seconds passed without an answer or the connection dropped before the lock answered. |
| `the lock answered for a different command; the outcome is unknown` | The lock's answer was for a different command. |
| `the lock answered but the reply could not be read; the outcome is unknown` | The lock answered, but GATTspeed couldn't read its reply. |
| `motor ACK reported failure_0x` followed by two characters | The lock said it didn't carry out the command. |
| `master code not enabled -- the lock reports it has been reset or was never provisioned` | The lock has no codes set up. It has been reset, or it isn't the lock you added. See [Notices and troubleshooting](troubleshooting-and-limits.md#notices-and-troubleshooting). |
| `no access code stored; the motor needs one` | Home Assistant has no saved code for this lock. |
| `the command ended without an accepted answer (…)` | For any other outcome, a short word in brackets tells you how the command ended. |

These are the cases where the bolt doesn't move and you get no message.

- An automation sent a command while a person's press was waiting.
- GATTspeed was still confirming the first command when a second one arrived asking for the same thing.
- A newer press replaced a waiting press.
- GATTspeed stopped retrying an unlock because it found the bolt unlocked or sent a later command.
- GATTspeed is still trying to lock the door in the background. Whenever a lock is being tried again like this, your press finishes without a message.
- The bolt jammed when the lock tried to lock it.

For each command GATTspeed sent, the [Radio sensor](#radio) still shows how the attempt ended. For example, you might see `Proxy by the door · Unlock refused · 1.2 s` or `Lock · could not connect · 60 s`.

## Jammed

If the lock entity shows **Jammed**, the last attempt to lock the door didn't lock the bolt. This is Home Assistant's standard jammed state. It's the only alert you'll see. GATTspeed sends no notification and shows no notice. If you want a message on your phone, you can make an automation that triggers on the Jammed state. See [the event `lockly_gattspeed_event`](automations.md#the-event-lockly_gattspeed_event).

GATTspeed also writes a warning to Home Assistant's log, such as "Front Door is jammed: the last lock did not lock the bolt", followed by a short word in brackets. If you share the lock with Apple Home through the HomeKit Bridge, the bridge passes on the jammed state.

If the bolt doesn't finish locking, the lock still records an ordinary lock in its log. The log alone can show a jammed bolt as locked. That's why GATTspeed uses a status read to check the bolt's actual position.

You may see Jammed in three situations.

1. If the lock says it couldn't finish a lock command from Home Assistant, your press finishes without an error. GATTspeed reads the bolt and then the lock's log. If the bolt reads unlocked or the read gets no answer, the entity shows Jammed. If the bolt reads locked, there's no jam. There's also no jam if the log shows that someone unlocked the door after the failed lock, for example to free the bolt. In that case, the entity shows Unlocked.

2. On a newer-command lock, your door contact may report that the door opened while the lock entity still shows **Locked**. If GATTspeed has no record of an unlock, it checks the bolt. If it’s locked, nothing changes. If it’s unlocked, GATTspeed checks the log once more. An unlock record explains why the door opened. Without one, the entity shows **Jammed** because the last attempt to lock didn’t finish. If either read gets no answer, the state stays as it was. On an older-command lock, opening the door never starts this check.

3. If the lock records a jam in its log for a lock command GATTspeed sent, the entity shows Jammed straight away.

When the bolt jams, GATTspeed stops retrying your press and ends any lock retries running in the background. It skips any lock command waiting behind the failed one, cancels the Home Assistant auto-lock if it was armed and stops watching for the hardware auto-lock.

You can still press Lock again. GATTspeed sends that as a new command. The Home Assistant auto-lock can also run the next time the door closes. Only a lock command can end in Jammed.

To clear a jam, remove whatever is blocking the bolt, then lock the door from Home Assistant or at the lock. The entity leaves Jammed only in the following cases. No timer clears it.

- GATTspeed gets confirmation that the bolt is locked. A bolt read can show Locked, a lock command from Home Assistant can be confirmed, or the lock status push through Cloud Notifications can show Locked. If only the lock's log says it locked, GATTspeed reads the bolt and uses that result. The lock's Bluetooth broadcast alone doesn't clear Jammed.
- GATTspeed hears that someone unlocked the door. An unlock record in the lock's log, a confirmed unlock from Home Assistant or a lock status push of an unlock action clears Jammed. A read or a lock status push that gives only the unlocked *position* doesn't clear it. A jammed bolt is usually already unlocked. Trying to unlock it at the door can change nothing, so the lock neither records nor reports an unlock. In that case the entity stays Jammed.
- You restart Home Assistant or reload the lock. GATTspeed doesn't save Jammed. After a restart the entity shows the bolt position from the first read, usually Unlocked.

## Entities

When you add a lock, its entities appear in Home Assistant. Home Assistant builds each entity ID from your lock's name and the entity name below. This guide uses the names so you can find the entities for your lock.

### The list

| Entity name | What it shows or does | When it exists | Category |
|---|---|---|---|
| The lock's own name | This is the main entity you use to lock and unlock the door. | Always | None |
| **Link** | It shows whether GATTspeed currently holds a Bluetooth connection to the lock. | Always | Diagnostic |
| **Battery** | It shows the lock's battery level as a percentage. | Always | Diagnostic |
| **Radio** | It describes the radio that carried your last lock or unlock command. | Always | Diagnostic |
| **Report Log** | You can turn on this switch to write a file to attach when you [report a problem](troubleshooting-and-limits.md#reporting-a-problem). | Always | Diagnostic |
| **Logbook** | This sensor shows the newest record of who used the lock. It belongs to a second device. | GATTspeed creates it once the Logbook is on and the lock has a feed. Once created, the sensor stays registered. | None |
| **Last operator** | This sensor shows the name or credential label from the last lock or unlock, or **No name**. It supplies the choices under **Who**. | Always | Diagnostic |

All these entities are enabled when GATTspeed creates them. You may see up to two devices on the page for your lock. They're the lock itself and "&lt;lock name&gt; Logbook".

To start an automation when someone locks or unlocks, choose [**Lockly Dispatch Automation**](automations.md). GATTspeed also sends [`lockly_gattspeed_event`](automations.md#the-event-lockly_gattspeed_event) on Home Assistant’s event bus. Existing automations can keep listening for it.

GATTspeed leaves out the following entities.

- You can see signal strength on the setup confirmation screen and in Download diagnostics. GATTspeed has no signal-strength entity because the lock stops announcing itself while connected. An entity would keep showing the same reading.
- If you want one entity to tell you that the bolt is thrown and the door is closed, combine the lock and your door contact in a template. The lock alone can't reliably tell you both things, so GATTspeed doesn't provide a "secured" entity.
- Your door contact keeps its own state and history. GATTspeed listens to the contact you choose in the lock's settings and doesn't create a door entity for it.
- GATTspeed has no hold switch or number entities.

### The lock

The lock entity shows **Locked**, **Unlocked**, **Locking**, **Unlocking** or **Jammed**. When you press Lock or Unlock, the entity can show Locking or Unlocking until the lock answers. It stays Unlocking through any retries. The lock supports only Lock and Unlock, with no "open" action or code entry. To see who used it, look in its attributes. There's no "changed by" field.

When the lock answers "accepted", the entity shows the state you asked for, even if the bolt is still moving. It returns to the previous state only if the lock answered no, GATTspeed got no readable answer or it sent nothing. See [what the lock entity shows after a press](#what-the-lock-entity-shows).

You can use Jammed to trigger an automation. HomeKit Bridge also passes that state to Apple Home. A restart clears Jammed. See [how a jam starts and ends](#jammed) and [what each command error means](#messages).

| Attribute | When it appears | What it holds |
|---|---|---|
| `command_unconfirmed` | Always | It is true if the lock accepted a command and GATTspeed couldn't confirm the bolt position, or if GATTspeed sent a command and got no readable answer. See [how GATTspeed confirms a command](#what-the-lock-entity-shows). |
| `lock_retry` | It appears only while an unsuccessful lock is waiting for another try. | It gives the retry `id`, the UTC time in `since`, the current try in `round` and the person who pressed Lock in `by`. The name is empty for an automation. The attribute stays after the last timed try, without a notice. |
| `lock_log` | Always | This shows the lock's newest record in the same words as the Logbook, such as "Mary unlocked by PIN pad". It stays empty until there's a record. |
| `user` | Always | This gives the person's name, the Home Assistant user who sent the command, a slot number or "Auto" when the door locked automatically. It's empty when nobody is named. |
| `method` | Always | This gives the lock's own name for the kind of record. You'll find the more readable wording in `lock_log`. |

A thumbturn, key, Home Key or lock-button record never uses a slot number to name a person, so `user` is empty for those records. GATTspeed leaves the lock's internal notices out of `lock_log`, `user`, `method` and the Logbook. Even several notices in a row leave the last visible record in place.

### Link

When Link is on, GATTspeed holds a Bluetooth connection to the lock. **Off is the normal resting state.** GATTspeed lets go when nothing needs the lock and connects again when you press Lock or Unlock. See [how GATTspeed shares the connection](how-it-works.md#how-your-lock-works-with-home-assistant).

You can see Link changes in the entity's own history. GATTspeed doesn't add a Logbook entry for a Link change.

Home Assistant's own Activity screen does list Link changes, as "Connected" and "Disconnected".

### Battery

Battery shows the charge as a percentage. It updates only when GATTspeed gets an answer to a status read, such as the read after a command. If the lock says it can't measure the battery or the reading isn't believable, you'll see **unknown**. In either case the sensor never shows 0 or the last good reading.

### Radio

After each lock or unlock command GATTspeed sends, Radio shows which radio held the connection, which command it carried, how the attempt ended and how long it took. For example, you might see `Proxy by the door · Unlock · 2.0 s`. The same details are available in `radio`, `command`, `result` and `seconds`.

A local operation at the door or a read of the lock doesn't add a line. If you restart Home Assistant, the last line stays until GATTspeed sends its first command after the restart.

### Report Log

Turn **Report Log** on to write the lock's records to a file you can attach to an issue. Turn it off to finish the file. Turning it on while it's already writing doesn't start a second file. If the file stops accepting new lines, the switch turns itself off.

GATTspeed saves the switch state with the lock's entry, so if it was on before a restart, it still shows on just afterwards. The switch has two attributes, **File** and **Folder**. **File** shows just the name of the part being written. See [Security and privacy](security-and-privacy.md) and [Reporting a problem](troubleshooting-and-limits.md#reporting-a-problem) for what the file contains and which details GATTspeed masks.

If you use the Report Log attributes in a template, use the lowercase keys `file` and `folder`.

### The Logbook sensor

You'll find the **Logbook** sensor on a second device called "&lt;lock name&gt; Logbook". Its device page links back to the lock under "Connected via". While the sensor is available, its state reads `active`. Keeping that state fixed keeps the sensor visible on the Activity card without adding a line for the sensor itself. GATTspeed updates the attributes once per new record.

| Attribute | What it holds |
|---|---|
| `event_id` | This is the lock's record number. |
| `lock_log` | This describes what happened, such as "Mary unlocked by PIN pad". |
| `user` | This names the person in the same way as the lock entity. |
| `method` | This gives the lock's own name for the kind of record, just as it appears on the lock entity. |
| `when` | This gives the time the record happened, in UTC. |

The attributes are empty until the first record arrives. Only the newest change a person can see updates them. If an older record arrives late, the attributes keep the newer one. Editing or importing names later leaves the latest record as it was.

GATTspeed adds the **Logbook** sensor when [**Enable Logbook**](settings.md#logbook) is on and the lock has a [feed](how-it-works.md#how-home-assistant-hears-changes-the-feeds). It checks the following sources in order.

1. You’ve chosen a door contact. This counts on both lock families, even though only a newer-command lock reads the activity log in response to door movement.
2. Your lock is paired to Apple Home.
3. Cloud Notifications are on and GATTspeed has heard a lock status push of a bolt movement. GATTspeed remembers that push across a restart.
4. GATTspeed has heard the lock's Bluetooth broadcast record since the last start. After a restart, it needs to hear one again.

Without any of these feeds, GATTspeed reads the lock's log too rarely to keep up. GATTspeed then sends no automation event and writes no new Logbook entries. If it has never created a Logbook sensor and device, it waits until the lock has a feed and the Logbook is on. You can still read the lock, see the bolt's state, record a Report Log and use diagnostics.

If the lock loses its only feed, for example when you remove its only door contact, the sensor becomes unavailable. It keeps its history and settings. When it becomes available again, it shows only future records. Losing the Bluetooth connection doesn't make the sensor unavailable, so your automation won't mistake "unavailable, then back" for two arrivals.

If you turn the Logbook off, an existing sensor becomes unavailable. GATTspeed keeps the latest sensor record and entries already written. When you turn it back on, new entries resume with the next qualifying record. Records already processed with the switch off aren't replayed. A lock with a feed can still send automation events while the Logbook is off.

You can read the Logbook entries on the Logbook device's page and on Home Assistant's Activity screen. The lock's own card doesn't show them. Restarting Home Assistant adds no Logbook entry. Reloading the integration can add one "changed to active".

If the lock status push has already updated the bolt position, reading the matching record usually doesn't send a second automation event. When GATTspeed reads the lock's records after that push, the newest lock or unlock record can still send an event if it changes the bolt position shown in Home Assistant.

### Show the Logbook on a dashboard

To see recent Logbook entries on your dashboard, add Home Assistant's **Activity** card. You'll find it under **By card**. It doesn't appear under **By entity**.

Use a dashboard you can edit. If Home Assistant asks you to **Take control**, you can choose another dashboard instead. Once you [take control of a generated dashboard](https://www.home-assistant.io/dashboards/dashboards/#taking-control-of-a-generated-dashboard), Home Assistant stops adding new devices to it automatically. You can't undo that choice.

1. Open the dashboard and select the pencil to edit it. On a phone, you may find **Edit dashboard** in the three-dot menu.
2. Select **Add card**. If your dashboard has sections, select **+** in the section where you want the Logbook.
3. Choose **By card**, type `Activity` in **Search cards** and select **Activity**.
4. Select **Add target**, then **Devices**. Search for your lock's name, or type `Lockly` to see all your Lockly devices.
5. You may see two devices with your lock's name. Choose **&lt;lock name&gt; Logbook**, the one with **Logbook** at the end. Check the preview for recent entries.
6. If you like, give the card a **Title** or change **Hours to show**. The default is 24 hours. If the card shows only one lock, set **Name detail** to **Entity**. Otherwise, Home Assistant leaves out the person's name. You can leave **State filter** as it is.
7. Select **Save**, then **Done**.

If you can't find the Logbook device, check that [**Enable Logbook**](settings.md#logbook) is on and the lock has a [feed](#the-logbook-sensor).

For example, you might see "Alex" on the left and "unlocked by PIN pad" on the right, with the time underneath. You'll see "Auto" in place of a name when the door locks automatically, whether the hardware auto-lock or the Home Assistant auto-lock triggered it.

To show several locks on one card, select **Add target** again for each lock and choose its Logbook device.

<details>
<summary>See the YAML for an Activity card</summary>

Select **Show code editor** to see the YAML. Home Assistant fills in the Logbook device's ID when you select it. This example shows the last 48 hours.

```yaml
type: logbook
target:
  device_id:
    - <your Logbook device's ID>
name_detail: entity
hours_to_show: 48
```

</details>

### When an entity is unavailable

| Entity | When it becomes unavailable |
|---|---|
| Lock, Battery | These are unavailable only while GATTspeed is unloading the lock, the entry hasn't loaded or setup is failing. They stay available when GATTspeed lets go of the lock, which is its normal resting state. |
| Link, Radio, Report Log | Losing the connection never makes these unavailable. You can still check why a command failed or turn on a report. |
| Logbook | This sensor is unavailable while the Logbook is switched off or the lock has no feed. |

Each entity updates when the link reports a change. None polls the lock.

### The device page

Each lock has its own device page. It lists Lockly as the manufacturer and shows the lock's name, model, firmware version and Bluetooth module version. The model and firmware appear after GATTspeed's first status read.

<!-- nav -->

---

Next: [The lock's settings](settings.md) · [Back to the start of the guide](user-guide.md)
<!-- /nav -->

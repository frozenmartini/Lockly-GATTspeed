# Troubleshooting and limits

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

<details open>
<summary><b>Troubleshooting and limits</b> (this page)</summary>

*What to do when you see a notice, how to sign in again, how to report a problem and the limits.*

- [Notices and troubleshooting](#notices-and-troubleshooting)
  - [Every notice, and what to do](#every-notice-and-what-to-do)
  - [Signing in again (re-authentication)](#signing-in-again-re-authentication)
  - [When Lockly refuses the saved sign-in](#when-lockly-refuses-the-saved-sign-in)
  - [The fix for "notification settings need a change"](#the-fix-for-notification-settings-need-a-change)
  - [The fix for "no notifications from the Lockly Cloud Notification Server"](#the-fix-for-no-notifications-from-the-lockly-cloud-notification-server)
  - [Cannot connect](#cannot-connect)
  - [When the Lockly app, Apple Home or a hub has the lock](#when-the-lockly-app-apple-home-or-a-hub-has-the-lock)
  - [Command errors](#command-errors)
  - [No notifications, or no name on an event](#no-notifications-or-no-name-on-an-event)
  - [Other warnings in Home Assistant's log](#other-warnings-in-home-assistants-log)
- [Reporting a problem](#reporting-a-problem)
  - [Send two things](#send-two-things)
  - [Record a Report Log](#record-a-report-log)
  - [What is hidden and what is not](#what-is-hidden-and-what-is-not)
  - [Download diagnostics](#download-diagnostics)
  - [What to put in the issue](#what-to-put-in-the-issue)
- [Known limits](#known-limits)
  - [Hubs, camera locks and Apple Home](#hubs-camera-locks-and-apple-home)
  - [Only one connection at a time](#only-one-connection-at-a-time)
  - [When a change reaches Home Assistant](#when-a-change-reaches-home-assistant)
  - [Cloud Notifications](#cloud-notifications)
  - [Setup, radios and Home Assistant](#setup-radios-and-home-assistant)
  - [After a Home Assistant restart](#after-a-home-assistant-restart)
  - [Security](#security)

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

## Notices and troubleshooting

When Lockly GATTspeed needs your attention, Home Assistant shows a notice at the top of **Settings** or in the bell. Some notices include a fix. Two concern Cloud Notifications. A **feed** tells Home Assistant about a change it did not make. [How Home Assistant hears changes](how-it-works.md#how-home-assistant-hears-changes-the-feeds) explains how Cloud Notifications and the other feeds work.

### Every notice, and what to do

| Notice | Why you see it | What you can do |
|---|---|---|
| **Lockly account sign-in stopped working** | Lockly refused the account’s saved sign-in. | Open the [Repairs notice](#when-lockly-refuses-the-saved-sign-in) and sign in once for the account. Bluetooth control continues. |
| **Sign in to resume Cloud Notifications** | An enabled feed needs a new Lockly session. | Sign in from the Repairs notice. Your Remember preference stays as set. |
| **{lock}: Lockly notification settings need a change** | The notice in Settings lists only the settings that stop or delay this lock's notifications. You may see "Lock Activity is off", "Lock Activity of own is off", or "HomeKit Unlock Push Notifications is off" (only when the lock reports that it is paired to Apple Home). The notice can also name one power saving setting, such as "Scheduled power saving is on", "Power Saver is on", "Max Power Saver is on", or "Power saving is on". For example, you might see "Lock Activity is off and Power Saver is on". | Open the notice and choose **Correct the settings for me** or **I'll change them in the Lockly app**. Both choices are explained below. |
| **{lock}: no notifications from the Lockly Cloud Notification Server** | You see this in Settings when the lock has reported its last 3 changes over Wi-Fi without a matching notification from the server. Locking, unlocking and the lock's state still work. Only the person's name on an event or a phone notification can be late or missing. | Open the notice and choose the fix. The steps below explain what the server check can tell you. |
| **System error. Please try again or contact customer service** | The lock answered "unknown command" three times within an hour. The bell notice shows the lock's name and uses the Lockly app's wording. | This notice never asks you to sign in. It clears the next time the lock accepts its codes at setup. If it keeps coming back, reload the lock or restart Home Assistant. If the lock has had a factory reset, add it again. |
| **The lock returned a password error. Please log in again to fix it.** | The lock answered "wrong password" three times within an hour. This is what you see after the master code was changed on the keypad. Along with the bell notice, Home Assistant opens its re-authentication prompt. | Complete re-authentication. If your saved sign-in fetches the new codes, you won't need to fill in the **Sign in to Lockly** form. When it finishes, you'll see "The lock's codes were updated." |
| **Retrying setup** or **Re-authentication needed** | Home Assistant shows these messages on the lock's entry if GATTspeed couldn't reach the lock at startup or the lock refused its codes. Home Assistant shows the reason and tries again later. | If GATTspeed couldn't reach the lock, follow the steps under "Cannot connect" below. A third "wrong password" refusal starts re-authentication. |

For the system error and password error notices that can stay after you remove a lock, see [what removal leaves](install-and-setup.md#what-removal-leaves).

Not every refusal counts. If the lock refuses a read within 5 seconds of a lock or unlock command from GATTspeed, or within 5 seconds of the lock status push that the bolt moved, GATTspeed treats the lock as busy. That refusal does not count toward a notice.

If your lock uses the older of Lockly's two command sets, it's an older-command lock. On these locks, "master code error" most likely means the [one-time value](how-it-works.md#older-command-locks) the lock needs for a command has gone stale. You won't see a notice. Before the next command, GATTspeed reads the lock's status to get that value again.

Only "wrong password" and "unknown command" refusals follow the three steps below.

### Signing in again (re-authentication)

When a lock refuses its codes, GATTspeed counts only that lock's code refusals over the past hour. The lock's answer determines whether you'll need to sign in again.

1. The first "wrong password" refusal, or the first "unknown command" refusal, shows nothing. The two kinds are counted separately.
2. On the second refusal of the same kind, GATTspeed quietly fetches the codes again with your saved sign-in. If the codes have changed, GATTspeed saves them and reloads the lock.
3. On the third "wrong password" refusal, you'll see "The lock returned a password error. Please log in again to fix it." Home Assistant opens re-authentication. On the third "unknown command" refusal, you'll see "System error. Please try again or contact customer service". That notice never opens the sign-in form. You can find both messages in the [notices table above](#every-notice-and-what-to-do).

When re-authentication starts, GATTspeed first tries your saved sign-in once, without asking you. If that settles it, you're done. Otherwise, you'll see the **Sign in to Lockly** form. If GATTspeed fetches the same codes the lock already refused, it asks you to sign in instead of trying those codes again. This keeps you from getting caught in a loop.

When re-authentication finishes, you'll see **The lock's codes were updated.** If you sign in with a different Lockly account, GATTspeed moves the lock to that account.

### When Lockly refuses the saved sign-in

If Lockly refuses your saved email address and password hash, you'll find one card in **Repairs** at the top of **Settings**. The card, "Lockly account sign-in stopped working", gives Lockly's reason: "wrong password", "account disabled", "account no longer exists" or "sign-in refused".

GATTspeed stops using that sign-in for every lock on the account. Repeated attempts with a refused sign-in can lock the account, so GATTspeed never tries it again. You can still lock and unlock over Bluetooth, and the lock's state still updates. Sign in again to import names or resume Cloud Notifications for that account.

The card points you to **Account settings** so you can sign in again.

1. Select the **Account settings** button at the top of the Lockly GATTspeed integration page or choose **Account settings** from the three-dot menu on a lock's card.
2. On the **Lockly account sign-in** form, sign in with your Lockly **Email address** and **Password**.

A successful sign-in restores the session for installed locks on the account and clears the card. The account’s [Remember setting](settings.md#account-settings) controls whether GATTspeed also saves reusable credentials.

While the account sign-in is unavailable, GATTspeed also can't use it to fetch new lock codes quietly after a refusal.

### The fix for "notification settings need a change"

Open the notice to see the **Lockly notifications** menu. It tells you which settings need attention. "These settings on the lock stop or delay its notifications: {settings}."

To let GATTspeed change the settings, choose **Correct the settings for me.** The line under that choice describes the changes, for example "Turns on Lock Activity and turns off Power Saver." GATTspeed connects to the lock and turns on only the notification settings that are off. It changes the HomeKit notification setting only while the lock is paired to Apple Home. If power saving is on, GATTspeed sets it to normal. It then reads back both the notification and power saving settings. It never turns a notification off or turns power saving on.

The notice clears when all the settings are right. If it stays, it shows one of these messages.

- "The lock is not running in Home Assistant right now. Try again once it has started."
- "The lock could not be reached, so nothing was changed. Try again in a minute."
- "The lock was asked, but these are still wrong: {settings}. Change them in the Lockly app, or try again."
- "The lock was asked to change them, but did not answer the check that followed. The next check updates this notice, or try again in a minute."

To change the settings yourself, choose **I'll change them in the Lockly app.** The notice clears immediately. It comes back at the next check if a setting is still wrong. In the Lockly app, you'll find *Lock Activity*, *Lock Activity of own* and *HomeKit Unlock Push Notifications* on the Notification page. On some models, the Battery Settings page also has *Power Saver*, *Max Power Saver* and *Custom*.

GATTspeed checks [newer-command locks](how-it-works.md#newer-command-locks) with their own Wi-Fi. It skips older-command locks and locks without their own Wi-Fi. It checks when the lock starts and about once a day. It also checks when you turn on Cloud Notifications, when you save a sign-in later, or when the lock first reports that it is paired to Apple Home. If the lock doesn't answer a check, nothing changes.

*Lock Activity* sends notifications for changes other than the account user's own, including the thumbturn, key, hardware auto-lock (the lock's own timer), touchscreen and other users. *Lock Activity of own* sends notifications for that user's changes and for every command from Home Assistant. When a switch is off, the lock holds the corresponding message until the Lockly app is opened. Commands given in the Lockly app still produce a message regardless of the switches.

With power saving on, the lock puts its Wi-Fi to sleep, so its messages arrive less reliably.

### The fix for "no notifications from the Lockly Cloud Notification Server"

Open the notice and choose the fix. GATTspeed sends nothing until you agree to the check.

1. The first screen asks **Check the Lockly Cloud Notification Server?** It explains, "…This check goes over the internet to Lockly's cloud server, using your saved Lockly sign-in." Press **Check**.
2. If you see **Subscription missing**, the server no longer has the subscription for your lock. The screen says "…so it sends Home Assistant nothing for this lock. Subscribe again?" Press **Subscribe**. The notice clears when the subscription succeeds.
3. If you see **The server is working**, the server still has the subscription. The message continues, "…but it has stopped sending {lock}'s notifications. Check that {lock}'s time zone is set correctly in the Lockly app." Press **OK** to clear the notice. It comes back after 3 more changes without a notification. If the lock's time is an hour off, notifications stop; choosing a zone without daylight saving brings them back.

If the check or subscription can't finish, the notice stays and shows one of these messages.

- "The lock is not running in Home Assistant right now. Try again once it has started."
- "Could not reach the Lockly Cloud Notification Server. Try again later."
- "Could not subscribe {lock} again. Try again later."
- "Cloud Notifications is not running for {lock}, so there is nothing to check."

The notice clears on its own the next time GATTspeed pairs the lock status push with Lockly's notification. It also clears if you switch off Cloud Notifications, sign out, move the lock to another account or unload it. Restarting Home Assistant or reloading the lock clears the notice and starts the count again.

You'll never see this notice for an older-command lock, a lock without a name from the Lockly app, or a lock that shares its name with another lock on the same account.

### Cannot connect

Your lock accepts one Bluetooth connection at a time. What you see in Home Assistant depends on when GATTspeed tries to reach it.

- During setup, the form opens again if you see "Could not reach the lock. It may be out of range, or something else may be connected to it -- it accepts only one connection at a time." If Home Assistant has no Bluetooth radio that can make connections, setup stops without saving anything. The message asks you to add a built-in or USB adapter, or to place an ESPHome Bluetooth proxy near the lock. If you run Home Assistant in a container, you need to pass the adapter through to Home Assistant.
- If you see **"The lock rejected the codes for that entry -- it is probably a different lock."**, either you chose the wrong lock from your account or the lock's master code has changed. Choose the other lock or sign in again to fetch the current codes.
- When Home Assistant starts, the lock shows "Retrying setup" until GATTspeed connects. The lock's entities appear only after that connection succeeds.
- When you send a command, the lock entity shows Locking… or Unlocking… while GATTspeed tries to connect. After up to 60 seconds, you see "The lock could not be reached, so the command was not sent". The [**Radio** sensor](using-the-lock.md#radio) then says "could not connect". If you asked it to lock, GATTspeed keeps the command and [tries again](using-the-lock.md#when-a-lock-does-not-succeed).
- When the lock is idle, the [**Link** sensor](using-the-lock.md#link) turns off as soon as the connection ends. GATTspeed waits until it has work to do before it connects again.

If GATTspeed can't connect, try these steps in order.

1. Check that the lock is within range of a Bluetooth adapter or proxy. Placing a proxy near the lock is the usual fix.
2. Close the Lockly app on nearby phones and wait a minute.
3. Check the **Radio** sensor to see which radio carried the last connection. GATTspeed skips radios that are offline, have no free connections or can't hear the lock, and tries the others.

An ESPHome Bluetooth proxy running a version before 2026.10 can stay busy after GATTspeed gives up on a connection, until the attempt times out on the proxy.

### When the Lockly app, Apple Home or a hub has the lock

Your lock accepts just one Bluetooth connection at a time. If the Lockly app, Apple Home or a hub can’t connect while GATTspeed is using the lock, try again once GATTspeed lets go. On an older-command lock, that’s as soon as the work finishes. On a newer-command lock, GATTspeed can [stay connected for another 60 seconds](how-it-works.md#how-long-it-stays-connected) after a command or certain reads.

If you’re registering a fingerprint in the Lockly app, the app can hold the connection for about 3 minutes. During that time, GATTspeed can’t hear the lock and Apple Home can’t connect.

A Secure Link WiFi Hub or Secure Link with Matter Support uses the same Bluetooth connection to carry out commands from the Lockly app. Each command takes about 20 seconds. While the hub holds the Bluetooth connection, other devices can’t hear the lock’s broadcast. Keep your hub and the Lockly app for remote control through the app.

### Command errors

If you see a message after asking the lock to lock or unlock, the [command messages table](using-the-lock.md#messages) explains what it means and what you can do. If the door fails to lock, GATTspeed [tries again automatically](using-the-lock.md#when-a-lock-does-not-succeed) without showing an error. If the bolt jams, you'll see [**Jammed** on the lock entity](using-the-lock.md#jammed). Home Assistant does not show a separate notice.

### No notifications, or no name on an event

If an event arrives late or leaves out the person's name, check how [Home Assistant hears about the change](how-it-works.md#how-home-assistant-hears-changes-the-feeds).

1. On a newer-command lock, check that you’ve set up the lock’s own Wi-Fi in the Lockly app. If you have an older-command lock, check the [Bluetooth broadcast](how-it-works.md#bluetooth-broadcast) instead. The remaining cloud checks apply only to newer-command locks.
2. If your lock supports cloud updates, open **Cloud feed** and check that **Receive cloud updates** is on. You can leave **Remember my Lockly sign-in** off. If **Repairs** shows **Sign in to resume Cloud Notifications** or **Lockly account sign-in stopped working**, open the notice and sign in once for the account.
3. In the Lockly app, check that *Lock Activity* and *Lock Activity of own* are on and that power saving is off. You can also use the notification settings fix described above. With all notifications off, the lock sends nothing.
4. Check the lock's time zone in the Lockly app. One known cause is a time zone with daylight saving chosen in the Lockly app on an iPhone (see [Known limits](#known-limits)).
5. If two locks on the account share a name, GATTspeed can’t tell which lock the app notification belongs to. It reads the lock’s own record to look for a name. Give each lock a different name in the Lockly app, then [import names from Lockly](settings.md#read-names-from-your-lockly-account).

Even if no notification arrives, GATTspeed [reads the lock a little later](how-it-works.md#cloud-notifications). You'll see the state change later, along with a [Logbook entry](using-the-lock.md#the-logbook-sensor) if the Logbook is on.

### Other warnings in Home Assistant's log

- If you see "Report Log for <label> stopped: its file could not be written", check whether the disk is full or read-only. The Report Log switch turns off, and the lock keeps working.
- If you see "Report Log for <label> could not carry on, so it was switched off", turn the switch on again to start a new file.
- If you see "Cloud Notifications not joined/left/forgotten", a request to Lockly or Google failed. You won't see a notice in Home Assistant. If signing off failed, [an old registration may stay on your account](install-and-setup.md#removing-a-lock).

## Reporting a problem

Report the problem on the project's GitHub issues page at <https://github.com/frozenmartini/Lockly-GATTspeed/issues>. Anyone can read an issue, so read each file before you attach it.

### Send two things

Attach both files if you can.

1. The Report Log shows what GATTspeed did while the problem was happening.
2. The diagnostics download shows the lock and integration as they are now. You can download it even if GATTspeed can't reach the lock.

### Record a Report Log

1. Open the lock's device page in Home Assistant and turn on **Report Log** in the diagnostic group. The switch is available even when GATTspeed can't reach the lock.
2. Reproduce the problem or wait for it to happen again. Write down the time you see it, in your local time.
3. Turn **Report Log** off to finish the file.
4. Look for the `.jsonl` file in the `lockly_gattspeed/reports` folder inside your Home Assistant configuration folder. The switch's **File** attribute shows the part being written, and **Folder** shows where to find it. In `report-<model>_<number>-<time>.jsonl`, the time is when you turned on the switch, in UTC. The folder's `README.txt` also explains the file names.
5. If you find several parts, collect all of them, including the files whose names end in `_p2`, `_p3` and so on (a report is split at 8 MB, as explained below).
6. Open an issue and attach every part. See "What to put in the issue" below for what to include.

The Report Log keeps writing until you turn it off. If you restart Home Assistant while recording, the switch shows on again immediately. Turn it off once you have what you need. GATTspeed sends nothing anywhere. The files stay in your Home Assistant configuration folder until you delete them, even if you [remove the lock](install-and-setup.md#removing-a-lock).

If the problem happens while you're first adding the lock, write down the exact message and the steps you took. The Report Log can't record that first setup or its test connection because the lock doesn't have an entry yet. You can copy the relevant lines from Home Assistant's own log under Settings, System, Logs. Read them first because the log doesn't hide personal details.

Once the lock has an entry, the Report Log records signing in again and importing names while the switch is on. GATTspeed never writes codes to the report.

A test connection started later from an existing lock's settings is recorded too, which is why the readme in the report folder lists setup activity.

Each report is a file in `<config>/lockly_gattspeed/reports/`, such as `report-PGK728WRHK_1-20261210T081500Z.jsonl`, where `<config>` stands for your Home Assistant configuration folder. GATTspeed uses the lock's model and a number, then the start time. It never puts the name you gave the lock in the file name. Inside, it records what the lock and GATTspeed do, and partly hides names, addresses and similar details.

When a report grows past 8 MB, GATTspeed continues it in `…_p2.jsonl`, then `…_p3.jsonl` and so on. The switch's `file` attribute follows the part currently being written, and `folder` gives its location.

If you reload the lock or restart Home Assistant while recording, the switch stays on and GATTspeed continues in the same file. Turning the switch on again while it's already writing also keeps the same file.

If the disk is full or the folder is read-only, GATTspeed can't write the report. The switch turns itself off, and you'll see "Report Log for *label* stopped: its file could not be written" in Home Assistant's log. The lock keeps working.

### What is hidden and what is not

The Report Log hides some identifying details. You can use this table to check what someone reading your report will still see.

| Detail | What appears in the Report Log |
|---|---|
| People's names | Each word keeps its first letter. The other letters become `x`, so "Mary" becomes "Mxxx". This applies to Home Assistant users and persons, and to the names of PINs, fingerprints, eBadges and cards. |
| Lock name | The report uses the model and a number. The name you gave the lock never appears. |
| Home Assistant entity IDs | Each ID keeps only its kind, such as `lock`. The rest is hidden. |
| Bluetooth addresses | Only the first two and last two characters remain visible. |
| Network and email addresses | An IP address keeps its first number, and a home network name keeps its ending (`.local`, `.lan`, `.home`). In an email address, each word keeps its first letter, so `jane.doe@example.com` becomes `jxxx.dxx@exxxxxx.cxx`. |
| Credentials | GATTspeed never writes codes, keys, passwords or tokens to the report. |
| Times | The report shows a timeline of when the door was used. |
| Bluetooth radios | The names you gave your radios remain visible, for example "Kitchen proxy". |
| Versions and settings | The report includes the Home Assistant version, the integration version, and the lock's model, firmware and settings. |

### Download diagnostics

The diagnostics download is Home Assistant's own. Open the lock's device page in Home Assistant.

In the **Device info** card, choose **Download diagnostics**.

- The file tells you how many locks are set up and gives each one a number in place of its name. For each lock, you can see whether it is loaded and connected, and which radio carried its last connection.
- It gives the lock's model and the lock command it uses, and the model's mark from the model list.
- It shows the lock's status, the state of the connection and the last few log records. The records give the slot number and kind of opening. They leave out people's names.
- It includes the lock's settings, whether the Report Log is on, and the Report Log label.

Even if the lock is disabled or setup failed, the file still gives you the summary and says the lock hasn't loaded.

The file hides the lock's Bluetooth address and Bluetooth name, master code, lock identifier (UUID) and house code. It also hides your email address, password hash, people's names, the door contact, the phones you chose for notifications, the Lockly home ID and the Report Log file name.

### What to put in the issue

- Describe what happened and what you expected. Give the local time when you saw the problem and include your time zone, since the files use UTC.
- Give the product name, the model code from the diagnostics download and the firmware version. Say [which family your lock belongs to](user-guide.md#a-supported-lock), newer-command or older-command.
- Say whether GATTspeed reaches your lock through a built-in adapter, a USB adapter or an ESPHome Bluetooth proxy. Give its approximate distance from the door. Leave out the signal level. This guide gives no signal threshold.
- Mention whether you also use the Lockly app, an Apple Home hub, a Secure Link WiFi Hub or Secure Link with Matter Support, or other locks in the same Home Assistant installation.
- Describe [your lock's settings](settings.md). Say whether you've set up a door contact (the separate sensor that tells Home Assistant if the door is shut) and whether you use the Home Assistant auto-lock, which locks after a delay when the door contact reports the door shut. Say whether Apple Home and Cloud Notifications are on. Include whether any phone in the Paddock gets phone notifications for this lock.
- Include your versions of Home Assistant and GATTspeed.
- Read every part of the Report Log and the diagnostics download, then attach them.

Keep your Lockly password, master code, house code and lock identifier (UUID) out of the issue. The files omit them, and you should never put them in the text.

If the [model list](supported-models.md) doesn't mark your model verified, say whether it works. A report of whether your model works is just as useful as a fault report.

## Known limits

The timing results cover the [four feeds](how-it-works.md#how-home-assistant-hears-changes-the-feeds). These are the door sensor, the Apple Home broadcast, Cloud Notifications and the Bluetooth broadcast.

GATTspeed never talks to the hub, so it works the same with or without one.

If you’re a **Sub Admin** for a lock, you’ll see it when you sign in only if your account has its master code.

GATTspeed never lists a lock unless its Bluetooth name starts with `PGK`, `PGD` or one of the known `LOCKLY` series names.

### Hubs, camera locks and Apple Home

A Lockly Bluetooth hub shares the lock’s one Bluetooth connection with GATTspeed and the Lockly app. The hub sends its own phone notifications for unlocks only. GATTspeed doesn’t use the hub or its notifications.

| Setup or action | What you can expect |
|---|---|
| A lock paired to a Secure Link WiFi Hub or Secure Link with Matter Support (`PGH200`, `PGH220`, `PGH230`, `PGH260`) | GATTspeed connects while the hub is idle; setup, locking and unlocking work as usual. |
| You send a command from the Lockly app through the hub while GATTspeed holds the connection. | The lock takes only one Bluetooth connection at a time. The command may fail or wait. |
| You unlock at the door while GATTspeed is connected and a hub is paired. | The hub can send the notification only after GATTspeed lets go. If you lock again by hand before then, you may never get the notification. GATTspeed lets go as soon as it finishes on an older-command lock. Only a newer-command lock can stay connected for up to 60 seconds afterwards. |
| You reset the lock to factory settings and add it to its hub again. | The hub keeps its own copy of the master code, and adding the lock again doesn't refresh it, so the hub may stop sending notifications. |
| A lock paired to an Apple Home hub (an Apple TV or HomePod) | As the lock's settings explain, GATTspeed waits while the hub is connected. This can delay GATTspeed commands, including the [Home Assistant auto-lock](settings.md#auto-lock-the-home-assistant-auto-lock), and the Logbook entry. Pairing directly with Home Assistant’s **HomeKit Device** integration avoids the wait, but you’ll lose **Apple Home Key**. |
| A lock paired to HomeKit Device | The state changes as soon as the lock announces the change. |
| A Lockly camera lock (Vision Zeno or Vision Elite) | They use their own hub, which does not use Bluetooth. |

### Only one connection at a time

The lock accepts one Bluetooth connection at a time. While GATTspeed [uses the connection](how-it-works.md#when-gattspeed-connects), the lock stops broadcasting and the Lockly app, Apple Home and any Bluetooth hub have to wait.

GATTspeed lets go of an older-command lock as soon as it finishes. On a newer-command lock, allow up to another minute after a command or certain reads. If you’re using the Lockly app to register a fingerprint, it can be about 3 minutes before GATTspeed hears the lock again.

Before you [add a lock](install-and-setup.md#add-the-lock), close the Lockly app on nearby phones. The setup test also needs the lock's only Bluetooth connection for a few seconds.

### When a change reaches Home Assistant

GATTspeed writes new entries only while the Logbook is on. If the lock status push is the only way a change reaches Home Assistant, the Logbook entry waits until GATTspeed next reads the lock. That usually happens when GATTspeed reads for another reason or at the end of the 60-second connection window. At the latest, it happens at the 6-minute read. The Apple Home broadcast is different: GATTspeed reads the lock after it on its own, as [How it works](how-it-works.md#apple-home-broadcast) explains, so the 6-minute read is not its limit.

For commands from Home Assistant on the newer-command lock, the 10th to 90th percentile range from a person's press to the Logbook entry was 3.6 to 5.9 seconds (median 4.7 seconds). For the Home Assistant auto-lock, the range was 3.65 to 4.65 seconds (median 3.8 seconds). Now and then an entry waits for a later read.

For PIN pad, RFID card, eBadge, Alexa and Google actions, the person's name can come from Lockly's notification or from a read of the lock. If Lockly's notification names nobody, GATTspeed sends the event immediately without a name. It skips the read that could have identified the person.

Your door may still lock and unlock even if you're missing notifications. Only the person's name and the phone notification are affected. See the [notification troubleshooting steps](#no-notifications-or-no-name-on-an-event).

### Cloud Notifications

Older-command locks don't receive Cloud Notifications; their changes come through the Bluetooth broadcast.

Turning off Cloud Notifications can leave one old device registration on your Lockly account if signing off fails. Google's side of the registration stays unused and is never deleted, as described under [removing a lock](install-and-setup.md#removing-a-lock).

The "Correct the settings for me" fix turns on the lock's notification switches. It never turns a notification switch off. On models with Wi-Fi power saving, it returns power saving to normal.

With Wi-Fi power saving on, the lock puts its Wi-Fi to sleep after a while. Its report may arrive late or never arrive.

Choosing a zone with daylight saving in the Lockly app on an iPhone can set the lock an hour ahead, and Lockly then sends no phone notifications; choose a zone without daylight saving. GATTspeed cannot detect or correct this time zone problem. The [server notice](#the-fix-for-no-notifications-from-the-lockly-cloud-notification-server) explains where to check the setting.

### Setup, radios and Home Assistant

- GATTspeed never cuts off a connection attempt on an ESPHome Bluetooth proxy older than 2026.10. The proxy can stay busy for up to about 20 seconds (the connection library's timeout).
- You can run several locks in one Home Assistant installation; GATTspeed sets no limit.
- If the Bluetooth library fails during the setup test connection, you may see Home Assistant's general "unexpected error" on the add screen in place of a GATTspeed message. If GATTspeed can't reach the lock when Home Assistant starts, Home Assistant tries setup again and shows its own "retrying setup" message.
- When you need to sign in again, the sign-in screen's title uses the lock's card name.

### After a Home Assistant restart

- If your lock showed **Jammed**, restarting Home Assistant clears that state even if the bolt is still stuck. GATTspeed keeps it only in memory. The next read or lock command shows the bolt's actual state again.
- If the Home Assistant auto-lock delay was counting down, a restart cancels that delay. The next time the door closes, a new delay starts. GATTspeed saves any [lock retry already in progress](settings.md#auto-lock-the-home-assistant-auto-lock) and continues it after the restart.

### Security

See [how the lock's messages are protected](security-and-privacy.md#how-the-locks-messages-are-protected).

The Visage Zeno refuses a recorded unlock re-sent 5 or 30 seconds later, and the bolt does not move.

Home Assistant controls how it stores your lock's codes; see [what Home Assistant stores](security-and-privacy.md#what-home-assistant-stores).

GATTspeed sends the same requests as the Lockly Android app. If Lockly changes its app or servers, signing in and Cloud Notifications may stop working until GATTspeed is updated. You can still lock and unlock with the codes GATTspeed has already saved.

<!-- nav -->

---

Next: [Supported models](supported-models.md) · [Back to the start of the guide](user-guide.md)
<!-- /nav -->

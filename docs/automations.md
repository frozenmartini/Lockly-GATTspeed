# Automations and several locks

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

<details open>
<summary><b>Automations and several locks</b> (this page)</summary>

*Using **Lockly Dispatch Automation**, checking who last used a lock, choosing one lock among several, the Logbook sensor and the event fields.*

- [Choosing when the automation runs](#choosing-when-the-automation-runs)
- [Checking who last used the lock](#checking-who-last-used-the-lock)
  - [When the phone condition applies](#when-the-phone-condition-applies)
- [The event `lockly_gattspeed_event`](#the-event-lockly_gattspeed_event)
- [How the Logbook sensor differs from the event](#how-the-logbook-sensor-differs-from-the-event)
- [Examples](#examples)
  - [Example: who unlocked the door](#example-who-unlocked-the-door)
  - [Example: door left unlocked](#example-door-left-unlocked)
- [Several locks](#several-locks)
  - [One Lockly account](#one-lockly-account)
  - [One Lockly home per Home Assistant](#one-lockly-home-per-home-assistant)
  - [Cloud Notifications](#cloud-notifications)
  - [Radios](#radios)
  - [Locks with the same name](#locks-with-the-same-name)
  - [Automations for one lock among several](#automations-for-one-lock-among-several)
  - [Removing one lock](#removing-one-lock)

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

To turn on a light when someone unlocks with a PIN, use the automation editor in Home Assistant.

1. Go to **Settings → Automations & scenes** and open or create an automation.
2. Select **Add trigger**, search for `Lockly` and choose **Lockly Dispatch Automation**.
3. Add your lock’s device as the target. If you have several locks and want the light to come on for just one, select only that lock.
4. Under **Locked / Unlocked**, choose **Unlocked**. Leave **Who** empty to include everyone. Under **How**, choose **PIN pad**.
5. Add an action to turn on the light you want, then save the automation.

To turn on the light for fingerprint unlocks too, add **Fingerprint** under **How**. Now either method works, and locking won’t turn on the light. To limit the automation to one person, choose their name under **Who**.

Lockly GATTspeed uses the **Last operator** sensor to identify the lock and fill in the choices under **Who**. You can [import names from Lockly or edit them in Home Assistant](settings.md#logbook). The sensor is under **Diagnostic** on the lock’s device page. Leave it enabled and visible when you target the device. If the editor offers the sensor itself as a target, you can select it directly.

Dispatch sends lock activity to your automations and can notify your phone. Dispatch needs a [feed](how-it-works.md#how-home-assistant-hears-changes-the-feeds), a way for GATTspeed to hear about changes it didn’t make. You can turn off the [**Logbook**](settings.md#logbook) and keep using the trigger.

If you just want lock notifications on your phone, choose your locks, people and methods in the [Paddock phone settings](settings.md#phone-notifications-the-paddock).

## Choosing when the automation runs

The trigger runs only when every field you fill in matches. Within each field, any one of your choices can match.

| Field | What to choose |
|---|---|
| **Locked / Unlocked** | Choose **Locked** or **Unlocked**, or leave the field empty for both. |
| **Who** | Choose one or more names. On an older-command lock, you can also choose a PIN, fingerprint, eBadge or RFID card label. Choose **No name** when you want to match records with no name. Leave the field empty to include everyone, even when there’s no name. |
| **How** | Choose one or more methods, such as **PIN pad** or **Fingerprint**. Leave the field empty to include all regular lock and unlock methods. |

Under **How**, **hardware** means the hardware auto-lock and **Auto lock** means the Home Assistant auto-lock. Neither names a person. If you select either or both of these methods and no others, leave **Who** empty or choose **No name**. The editor won’t let you save a person’s name with just these methods.

## Checking who last used the lock

If you want the automation to run for the person who just unlocked, choose them under **Who** on the trigger. You don’t need a separate condition.

A condition is useful when something else starts the automation. For example, when a motion sensor detects movement, you might want to check who last used the lock before turning on a light.

1. In the automation editor, select **Add condition** and search for `Lockly`.
2. Choose **Lockly last operator** and select your lock.
3. Under **Who**, choose one or more names or **No name**. To check the method as well, choose it under **How**.

The condition reads **Last operator** when the automation reaches that step. If someone else has used the lock in the meantime, the condition checks the more recent use. A [former name](settings.md#where-youll-see-a-new-name) can still match.

GATTspeed updates **Last operator** before **Lockly Dispatch Automation** runs for that lock. Home Assistant’s own **Lock unlocked** trigger can run sooner, while **Last operator** still shows the previous use.

### When the phone condition applies

**Lockly phone home/away** checks one phone’s Paddock presence tracker when the automation reaches the condition. Choose the phone under **Phone**, then **Home** or **Away** under **Phone is**. To check more phones, add the condition once for each and combine them with Home Assistant’s **And**, **Or** and **Not** blocks.

The [Paddock for phone notifications](settings.md#phone-notifications-the-paddock) is a list of phones. Adding a phone there doesn’t create the tracker this condition needs.

**Lockly last operator** needs at least one **Last operator** sensor. If you select several, every one must pass. In both Lockly conditions, a missing, unknown or unavailable reading fails the check, so a phone whose tracker is unknown counts as neither home nor away. To check that a phone is away, choose **Away**: a **Not** block around **Home** also passes when the tracker is unknown.

## The event `lockly_gattspeed_event`

If you already use `lockly_gattspeed_event`, your automation can keep listening for it on Home Assistant’s event bus. You can inspect it under **Events** in **Developer Tools**. The bus event doesn’t appear on Home Assistant’s Activity screen.

Dispatch sends the event for every way of locking or unlocking and can also send [phone notifications](settings.md#phone-notifications-the-paddock). Like the [Logbook](using-the-lock.md#the-logbook-sensor), Dispatch needs a feed. Events and phone notifications continue with the Logbook off.

Each lock or unlock sends one event, including repeated locks or unlocks. This applies both to your commands and to changes you did not make. The lock's internal notices never send an event.

The event tells you when the change really happened, not when GATTspeed learned of it. For a change read from the lock's record, GATTspeed uses the lock's own time. For your command, it uses the time the lock acknowledged it. For a broadcast, it uses the time GATTspeed heard it.

If the lock's [lock status push](how-it-works.md#cloud-notifications) has already updated the bolt position in Home Assistant, reading the corresponding record usually does not send a second event. When GATTspeed reads the lock's records after that push, the newest lock or unlock record can still send an event if it changes the bolt position shown.

When the [Cloud Notifications feed](how-it-works.md#cloud-notifications) brings the lock status push for a PIN pad, Fingerprint, Face ID, RFID card, eBadge, Alexa or Google operation, Dispatch can wait up to **4 seconds** for the person's name. If the name has not arrived by then, Dispatch sends the event without it. A notification that names nobody ends the wait immediately. A few PIN pad and Fingerprint uses, such as a guest's or staff member's code, never wait, because the lock records no person for them. Events from the other three [feeds](how-it-works.md#how-home-assistant-hears-changes-the-feeds) never wait for a name. Those feeds are the door sensor, the Apple Home broadcast and the Bluetooth broadcast.

The table lists the fields in `trigger.event.data` for automations that listen on the event bus. For example, the name is in `trigger.event.data.user`. With **Lockly Dispatch Automation**, you read the name directly from `trigger.user`.

| Field | What it holds |
|---|---|
| `entry_id` | This identifies the lock's entry in Home Assistant. |
| `lock_name` | This gives the lock's name. |
| `user` | This names the same person you see on the lock entity. It is empty when nobody is named. |
| `message` | This describes what happened, such as "unlocked by PIN pad". The Logbook sentence joins `user`, a space (" "), and `message`. |
| `event_id` | This is the lock's record number. It is empty for a lock status push because the push carries no record number. |
| `open_type` | This is the number the lock uses for this kind of record. |
| `event_name` | This is the lock's name for the record. The Logbook sensor calls it `method`. |
| `pwd_id` | This gives the number carried by the lock's record. A lock status push carries no slot. For an event from a push, the value is 0 for an app lock or unlock, the slot named in Lockly's notification, or empty. |
| `slot` | This identifies the person or credential slot even if it has no display name. Its formats are `person_<number>`, `pin_<number>`, `fingerprint_<number>`, `ebadge_<number>` and `card_<number>`. It is `null` if the event has no usable slot. |
| `relation_user_id` | This identifies the person referenced in the lock's record. It is empty for a lock status push. |
| `when_lock` | This is the lock's own time stamp for the record. It is empty for a lock status push. |
| `when_utc` | This tells you when the change happened, in UTC. |
| `frame` | This identifies the source of the data. A record read from the lock uses `anchored_door`, `anchored_command`, `current_offset` or `unverified`. A lock status push uses `push`, and a Bluetooth broadcast uses `advert`. |
| `trigger` | This tells you why GATTspeed read or announced the change. For example, the door may have moved, you may have sent a command, or the 60-second connection window may have ended. A name read or an unread lock status push can also trigger it. |
| `pulled_at` | This tells you when GATTspeed read the data. |
| `stamped_at` | This tells you where `when_utc` came from. It can come from the lock's record, your command's acknowledgement, a broadcast or a lock status push. GATTspeed uses the time of the read if it cannot trust the lock's time stamp. |
| `fired_at_record_time` | This is true when the event uses the time from the lock's own record. |
| `key` | Only events from a lock status push have this field, including pushes that confirm your own command. Its values are numbered in order and look like `push:7`. |
| `entity_id`, `device_id` | These identify the Logbook sensor and the Logbook device when they exist. |

An event from a lock status push describes a change that GATTspeed has yet to confirm by reading the lock's record. The fields marked "empty" for a lock status push are empty on that event, and both `frame` and `trigger` identify the push. For a Bluetooth broadcast, `relation_user_id` is 0 and the event has no `when_lock`.

On an older-command lock, the admin PIN uses `person_0`. If GATTspeed finds a fingerprint or RFID card by its alternate number, `slot` identifies its main slot. For those two methods GATTspeed reads a recorded 0 as 16. **Lockly Dispatch Automation** also supplies this identifier in `trigger.slot`.

You'll see `null` for GATTspeed's own commands, automatic locks, records that don't move the bolt, and door actions such as using the thumbturn, key, Home Key or lock button. Hearing a name at the door doesn't supply a slot. One-time PINs on an older-command lock also have no usable slot. A lock status push has `null` when GATTspeed can't identify a slot, even if it has a name it can use as text.

If you picked a name under **Who** in **Lockly Dispatch Automation** or a **Lockly last operator** condition, your automation keeps the text you saved. GATTspeed checks each new record against the current name and up to ten distinct former names for that person or slot, keeping the most recent ones. A former name still matches unless a person or credential on any running lock currently shows that name.
<!-- CHECK: How the Home Assistant editor displays a saved Who name no longer offered is unsettled. -->

If an import reads a usable list that no longer includes the slot, GATTspeed drops its former names. If a slot is deleted and reused between imports, GATTspeed can see that as one rename. An old name can then match the new person using that slot.

## How the Logbook sensor differs from the event

Use **Lockly Dispatch Automation** to act as soon as Dispatch reports a lock or unlock. If you need the full set of event fields, you can listen for `lockly_gattspeed_event`. Both can tell you about a change while the lock status push is the only source. Dispatch waits briefly for a name in the cases described above. Reading the matching record later usually won’t send another event. The newest record can still send one if it changes the bolt position shown in Home Assistant.

**Use the Logbook sensor** if you want your automation to run when GATTspeed reads the lock's own record. The sensor updates only if that record is the newest visible one, even when a lock status push has already announced the change. Its attributes are `event_id`, `lock_log`, `user`, `method` and `when`.

The event and Logbook sensor both need a feed. If you turn off [**Enable Logbook**](settings.md#logbook) for this lock, the event keeps firing. The sensor becomes unavailable and your automation stops receiving its new-record updates.

**Last operator** is a separate sensor. Its choices refresh when you edit or import names. You can read the former names from the last event in its `former_names` attribute. GATTspeed restores the sensor's state and record attributes together after a restart, so they can show earlier names until the next event. The raw event and GATTspeed's trigger payload omit `former_names`.

When you trigger on the Logbook sensor, **never trigger on its state**. It stays `active` while available, so a trigger with `to: active` never runs for a new record. Use a state trigger on the sensor **without `to:`**, which runs when an attribute changes. Each new record has a different `event_id`, so the sensor's attributes always change. If GATTspeed updates a name later, it leaves the attributes alone and your automation does not run a second time.

## Examples

### Example: who unlocked the door

Choose **Lockly Dispatch Automation**, select your lock and set **Locked / Unlocked** to **Unlocked**. To announce who unlocked it, add an action that speaks a message. You can use this template in the message field.

```jinja
{{ trigger.user | default('Someone', true) }} unlocked by {{ trigger.method_word }}.
```

If the record names nobody, you’ll hear “Someone”. On an older-command lock, you may hear the label of the credential that was used.

The trigger gives you the name in `trigger.user`, the action in `trigger.action` and the method in `trigger.method`. For example, a PIN unlock gives you `unlocked` and `keypad`. Use `trigger.method_word` for the words you’d say aloud, such as “PIN pad”. When GATTspeed can identify a person or credential slot, `trigger.slot` gives you its identifier, such as `pin_3`.

**Examples for the event bus and Logbook sensor**

The following YAML examples use the event bus or the [Logbook sensor’s attributes](using-the-lock.md#the-logbook-sensor). In the first example, the name comes from `trigger.event.data.user` because the automation listens for `lockly_gattspeed_event`.

In `configuration.yaml`, put the following automations under `automation:`. In `automations.yaml`, omit `automation:` and start with `- alias:`. In **Edit in YAML** for a single automation, start with `alias:` and align `triggers:`, `conditions:` and `actions:` with it.

This automation uses the event to notify your phone every time someone unlocks the door. Replace the example's notify service with your own.

```yaml
automation:
  - alias: "Who unlocked the Front Door"
    triggers:
      - trigger: event
        event_type: lockly_gattspeed_event
        event_data:
          lock_name: "Front Door"
    conditions:
      - condition: template
        value_template: "{{ 'unlocked' in trigger.event.data.message }}"
    actions:
      - action: notify.mobile_app_my_phone
        data:
          title: "Front Door"
          message: "{{ trigger.event.data.user | default('Someone', true) }} {{ trigger.event.data.message }}"
```

Set `lock_name` to the lock's name exactly as it appears. This lets you choose [one lock among several](#automations-for-one-lock-among-several). The condition checks the plain text of `message`, so check a real event in Developer Tools first.

If someone uses a thumbturn or key, or if the name arrives too late, `user` is empty and the notification says "Someone".

If your raw event filter or template compares `user`, it matches the displayed text. To follow PIN 3 through a rename, keep the example's lock filter and add this second item under `conditions:`.

```yaml
      - condition: template
        value_template: "{{ trigger.event.data.slot == 'pin_3' }}"
```

Different locks can use the same slot number. If you reassign PIN 3 on the selected lock, the template follows whoever uses that PIN next.

You can also use the Logbook sensor to announce who came home. This example sends the Logbook sentence to your phone.

```yaml
automation:
  - alias: "Announce who came home"
    triggers:
      - trigger: state
        entity_id: sensor.front_door_logbook
    conditions:
      - condition: template
        value_template: "{{ trigger.from_state.state == 'active' and trigger.to_state.state == 'active' }}"
    actions:
      - action: notify.mobile_app_my_phone
        data:
          message: "{{ state_attr('sensor.front_door_logbook', 'lock_log') }}"
```

Replace the example's entity ID with your sensor's entity ID. Leaving out `to:` lets the trigger react to attribute changes. It also fires when the sensor becomes unavailable or comes back. The condition skips both of those transitions.

### Example: door left unlocked

This automation checks both the lock and your [door contact](settings.md#door-contact-sensor). When the lock has been unlocked for 10 minutes, it sends you a message if the door has also been shut for 10 minutes.

```yaml
automation:
  - alias: "Front Door left unlocked"
    triggers:
      - trigger: state
        entity_id: lock.front_door
        to: "unlocked"
        for: "00:10:00"
    conditions:
      - condition: state
        entity_id: binary_sensor.front_door_contact
        state: "off"
        for: "00:10:00"
    actions:
      - action: notify.mobile_app_my_phone
        data:
          message: "The Front Door has been shut and unlocked for 10 minutes."
```

Use the entity ID of the door contact you chose in the lock's settings in place of `binary_sensor.front_door_contact`. Its `off` state means the door is closed. Use this automation if you only want a reminder. If you want GATTspeed to lock the door after a delay when the contact reports it shut, use the **Home Assistant auto-lock** in [the lock's settings](settings.md#auto-lock-the-home-assistant-auto-lock).

## Several locks

You can add as many locks as you like. Each lock has its own Home Assistant entry and lock device. Under each lock's card, Home Assistant shows two subentries. You'll find the lock device under **Lock** and the Logbook device under **Logbook** if the lock has one.

The **Logbook** subentry is empty until the lock first has a Logbook. GATTspeed then adds the Logbook device and sensor. The sensor is available only while the Logbook is on and the lock has a feed. If the lock loses its feed or you turn the Logbook off, the device and sensor stay there and the sensor shows **Unavailable**.

GATTspeed keeps a separate connection record for each lock, and each lock has its own single Bluetooth connection.

You can choose a door sensor and Home Assistant auto-lock delay for each lock. You can also check its Apple Home pairing and turn **Receive cloud updates** or [**Report Log**](using-the-lock.md#report-log) on or off where available. In the [Paddock](settings.md#phone-notifications-the-paddock), choose which locks notify each phone.

Home Assistant works with one Lockly home. All locks on a Lockly account share one sign-in. For Cloud Notifications, they share one connection to Lockly's MQTT server for the locks' status pushes and one registered device, but each lock has its own switch. The locks also share the radios that Home Assistant uses to reach them over Bluetooth. Each lock can use any radio that hears it.

### One Lockly account

Installed locks on an account share one sign-in session. Automatic sign-in is controlled by [Remember my Lockly sign-in](settings.md#account-settings).

If the account needs a new sign-in, Home Assistant shows one [Repairs notice](troubleshooting-and-limits.md#when-lockly-refuses-the-saved-sign-in). Sign in there once for the account. Bluetooth control and lock state keep working while the notice is open.

Reauthenticating a lock to a different account clears its old Cloud Notifications channel from Home Assistant. GATTspeed asks Lockly to remove the channel when the old account still has a usable session. If this was the last lock on the old account, Home Assistant deletes its saved sign-in and session.

### One Lockly home per Home Assistant

If your account has more than one Lockly home and you haven't added a lock yet, setup asks you to choose a home first. Home Assistant works with the locks in one Lockly home.

When you add a second lock, the picker lists only the account's locks in the first lock's home. If the account has no locks in that home, the picker lists all the account's locks. When there is just one lock to list, setup continues without showing a picker. When you sign in again for re-authentication, the picker lists every lock on the account regardless of home.

### Cloud Notifications

GATTspeed uses one connection to Lockly's MQTT server for the lock status pushes from every lock on an account. It registers one device for the whole account. You can turn off **Receive cloud updates** for one lock without affecting the others. [How Home Assistant hears changes](how-it-works.md#how-home-assistant-hears-changes-the-feeds) explains how the pushes work.

### Radios

Keep each lock within reach of a radio, such as an ESPHome Bluetooth proxy. GATTspeed connects to each lock separately. Each time it tries to connect, it asks radios that hear that lock and skips any radio busy with another connection attempt. It does not assign radios to particular locks.

You can read how GATTspeed [chooses a radio for a connection](how-it-works.md#radios-which-one-carries-the-connection).

### Locks with the same name

Lockly identifies the lock by name in a notification. If two locks on the same account share a name, GATTspeed ignores those notifications for both locks. The lock status push still updates the lock state. GATTspeed checks the lock’s activity log for a name to include in the event and, if enabled, the Logbook entry.

The lock picker warns you with “Some locks on this account share a name.” The **Cloud feed** page says “Another lock on your Lockly account has the same name as this one.”

Give each lock a different name in the Lockly app. In Home Assistant, open the [**Logbook** gear](settings.md#logbook) beneath a running lock on that account, turn on **Import names from Lockly** and press **Submit**.

### Automations for one lock among several

For **Lockly Dispatch Automation**, select just the device for the lock you want. If you choose the sensor directly, select that lock’s **Last operator** sensor.

If you listen for `lockly_gattspeed_event`, filter by `lock_name` or `entry_id`. The event example under [who unlocked the door](#example-who-unlocked-the-door) uses `lock_name`. If you trigger on Logbook entries, choose the **Logbook** sensor on that lock’s Logbook device, if it has one.

### Removing one lock

You can remove one lock without affecting the others. GATTspeed removes the shared sign-in token when you remove the account's last lock. [Removing a lock](install-and-setup.md#removing-a-lock) explains what else happens.

<!-- nav -->

---

Next: [Security and privacy](security-and-privacy.md) · [Back to the start of the guide](user-guide.md)
<!-- /nav -->

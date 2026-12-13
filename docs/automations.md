# Automations and several locks

Your automations can listen for the Lockly GATTspeed event `lockly_gattspeed_event` or react when the [Logbook sensor's attributes](using-the-lock.md#the-logbook-sensor) change.

## The event `lockly_gattspeed_event`

You can see the event under Events in Home Assistant's Developer Tools. GATTspeed sends it on the event bus. It does not appear on Home Assistant's Activity screen.

Your lock must have a [Logbook](using-the-lock.md#the-logbook-sensor) to send events. Dispatch sends the automation event for every way of locking or unlocking, and the [phone notifications](settings.md#phone-notifications-the-paddock) of the phones in the Paddock.

Each lock or unlock sends one event, including repeated locks or unlocks. This applies both to your commands and to changes you did not make. The lock's internal notices never send an event.

The event tells you when the change really happened, not when GATTspeed learned of it. For a change read from the lock's record, GATTspeed uses the lock's own time. For your command, it uses the time the lock acknowledged it. For a broadcast, it uses the time GATTspeed heard it.

If the lock's [lock status push](how-it-works.md#cloud-notifications) has already updated the bolt position in Home Assistant, reading the corresponding record usually does not send a second event. When GATTspeed reads the lock's records after that push, the newest lock or unlock record can still send an event if it changes the bolt position shown.

A feed is how Home Assistant hears about a change it did not make. When the [Cloud Notifications feed](how-it-works.md#cloud-notifications) brings the lock status push for a PIN pad, Fingerprint, Face ID, RFID card, eBadge, Alexa or Google operation, Dispatch can wait up to **4 seconds** for the person's name. If the name has not arrived by then, Dispatch sends the event without it. A notification that names nobody ends the wait immediately. A few PIN pad and Fingerprint uses, such as a guest's or staff member's code, never wait, because the lock records no person for them. Events from the other three [feeds](how-it-works.md#how-home-assistant-hears-changes-the-feeds) never wait for a name. Those feeds are the door sensor, the Apple Home broadcast and the Bluetooth broadcast.

You can use the following fields in an automation.

| Field | What it holds |
|---|---|
| `entry_id` | This identifies the lock's entry in Home Assistant. |
| `lock_name` | This gives the lock's name. |
| `user` | This names the same person you see on the lock entity. It is empty when nobody is named. |
| `message` | This describes what happened, such as "unlocked by PIN pad". The Logbook sentence joins `user`, a space (" "), and `message`. |
| `event_id` | This is the lock's record number. It is empty for a lock status push because the push carries no record number. |
| `open_type` | This is the number the lock uses for this kind of record. |
| `event_name` | This is the lock's name for the record. The Logbook sensor calls it `method`. |
| `pwd_id` | This identifies the slot named in the lock's record. A lock status push carries no slot. For an event from a push, the value is 0 for an app lock or unlock, the slot named in Lockly's notification, or empty. |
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

## How the Logbook sensor differs from the event

**Use the event** if you want the fastest response and the fullest set of fields. Only the event can tell you about a change while the lock status push is the only source. Dispatch sends it as soon as the push arrives, apart from the possible wait for a name. If the push has already updated the bolt position, reading the corresponding record usually sends no second event. The newest lock or unlock record in a read made after the push can still send an event if it changes the bolt position shown.

**Use the Logbook sensor** if you want your automation to run when GATTspeed reads the lock's own record. The sensor updates only if that record is the newest visible one, even when a lock status push has already announced the change. Its attributes are `event_id`, `lock_log`, `user`, `method` and `when`.

Both triggers require a Logbook. The event fires for every way of locking or unlocking. You cannot turn off the event or the sensor's record updates.

When you trigger on the sensor, **never trigger on its state**: the state is always `active`, so a trigger with `to: active` never runs for a new record. Use a state trigger on the sensor **without `to:`**, which runs when an attribute changes. Each new record has a different `event_id`, so the sensor's attributes always change. If GATTspeed syncs a name later, it leaves the attributes alone and your automation does not run a second time.

## Examples

In `configuration.yaml`, put these automations under the `automation:` key. If you use **Edit in YAML** in the automation editor or paste into `automations.yaml`, leave out the `automation:` line and start at `- alias:`.

### Example: who unlocked the door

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

You can add as many locks as you like. Each lock has its own Home Assistant entry, lock device and Logbook device. GATTspeed keeps a separate connection record for each lock, and each lock has its own single Bluetooth connection.

You choose the door contact, Home Assistant auto-lock, Apple Home, Cloud Notifications and [Report Log](using-the-lock.md#report-log) settings for each lock separately. The phones that get notifications are the home's, in the [Paddock](settings.md#phone-notifications-the-paddock): each phone chooses which locks notify it.

Home Assistant works with one Lockly home. All locks on a Lockly account share one sign-in. For Cloud Notifications, they share one connection to Lockly's MQTT server for the locks' status pushes and one registered device, but each lock has its own switch. The locks also share the radios that Home Assistant uses to reach them over Bluetooth. Each lock can use any radio that hears it.

### One Lockly account

You only need to sign in on the first lock. GATTspeed saves one sign-in and one sign-in token per Lockly account. Every lock on the account uses them, including a lock that had lost its sign-in.

If Lockly refuses the saved sign-in, you'll see one notice for all the account's locks, "Lockly account sign-in stopped working". Open the settings of any running lock on that account and use "Sync names from the Lockly app". GATTspeed saves the new sign-in for the whole account. A disabled lock or one that has not loaded cannot do this. In the meantime, you can still lock and unlock over Bluetooth and see the lock's state.

If you sign in with an email address for a different account, GATTspeed removes that lock from the old account's Cloud Notifications device. It also drops the old account's saved token if no other lock uses it.

### One Lockly home per Home Assistant

If your account has more than one Lockly home and you haven't added a lock yet, setup asks you to choose a home first. Home Assistant works with the locks in one Lockly home.

When you add a second lock, the picker lists only the account's locks in the first lock's home. If the account has no locks in that home, the picker lists all the account's locks. When there is just one lock to list, setup continues without showing a picker. When you sign in again for re-authentication, the picker lists every lock on the account regardless of home.

### Cloud Notifications

GATTspeed uses one connection to Lockly's MQTT server for the lock status pushes from every lock on an account. It registers one device for the whole account. You can turn off "Receive this lock's cloud notifications" for one lock without affecting the others. [How Home Assistant hears changes](how-it-works.md#how-home-assistant-hears-changes-the-feeds) explains how the pushes work.

### Radios

Keep each lock within reach of a radio, such as an ESPHome Bluetooth proxy. GATTspeed connects to each lock separately. Each time it tries to connect, it asks radios that hear that lock and skips any radio busy with another connection attempt. It does not assign radios to particular locks.

You can read how GATTspeed [chooses a radio for a connection](how-it-works.md#radios-which-one-carries-the-connection).

### Locks with the same name

A Lockly notification identifies the lock only by name. If two locks on the same account share a name, GATTspeed cannot tell which lock the notification belongs to. It drops those notifications, so Cloud Notifications cannot tell you who locked or unlocked either lock.

The lock status push and other features still work. GATTspeed reads the lock's own record to find the name for the event, and the name then appears in the Logbook.

The lock picker warns you with "Some locks on this account share a name". The Cloud Notifications page says "Another lock on your Lockly account has the same name as this one." Give each lock a different name in the Lockly app, then run "Sync names from the Lockly app" in the lock's settings.

### Automations for one lock among several

To have your automation react to just one lock, filter the event by either `lock_name` or `entry_id`. In the [example showing who unlocked the door](#example-who-unlocked-the-door), the `lockly_gattspeed_event` trigger filters on `lock_name`. If you use a sensor trigger, each lock has its own Logbook sensor on its own Logbook device.

### Removing one lock

You can remove one lock without affecting the others. GATTspeed removes the shared sign-in token when you remove the account's last lock. [Removing a lock](install-and-setup.md#removing-a-lock) explains what else happens.

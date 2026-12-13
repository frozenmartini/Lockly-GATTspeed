# How it works

## How your lock works with Home Assistant

When you lock or unlock your door from Home Assistant, Lockly GATTspeed sends the command directly to the lock over Bluetooth. A lock or unlock never goes through Lockly's servers. This section explains when GATTspeed connects, how long it stays and how it chooses a [Bluetooth radio](#radios-which-one-carries-the-connection). Some of the reads it makes depend on which family your lock belongs to. The guide calls them [newer-command locks and older-command locks](user-guide.md#a-supported-lock).

### One connection at a time

Your lock accepts **one Bluetooth connection at a time**. While GATTspeed is connected, the Lockly app on your phone, an Apple Home hub and a Lockly Secure Link WiFi Hub or Secure Link with Matter Support all have to wait. GATTspeed connects when it has work to do and lets go again so the app or a hub can use the lock.

If you open the Lockly app while GATTspeed is using the lock or in the minute afterwards, the app can't connect over Bluetooth. Wait about a minute and try again.

### When GATTspeed connects

GATTspeed connects to your lock only when it needs to do one of these things.

- It sends a lock or unlock command when you ask, including from a dashboard or by voice. An automation can send either command, and the Home Assistant auto-lock can ask GATTspeed to lock the door. The Home Assistant auto-lock is GATTspeed's timer for locking after the [door contact](settings.md#door-contact-sensor) reports that the door has shut. If the first attempt fails, GATTspeed keeps the connection between [attempts to lock or unlock](using-the-lock.md).
- If you've chosen a door contact for this lock, GATTspeed reads the lock's log when the door opens or closes. The contact is a separate sensor on the door. It provides the [door sensor feed](#door-sensor), one way Home Assistant hears about a change it didn't make.
- When [a feed](#how-home-assistant-hears-changes-the-feeds) calls for a read, GATTspeed checks what changed or who used the lock.
- When Home Assistant starts or you reload the entry, GATTspeed connects briefly to each lock to read its current state. This is called a status read. GATTspeed lets go as soon as it finishes.
- GATTspeed also makes routine reads. The sections on newer-command locks and older-command locks below explain which reads your lock needs.

If your lock drops the connection, for example because it goes out of range, GATTspeed waits until it needs the lock again. It then makes a fresh connection.

### How long it stays connected

After a command, or a read marked *Yes* in the table below, GATTspeed keeps the connection for **60 seconds**, or **30 seconds** on an older-command lock. If more work comes in during that time, GATTspeed uses the same connection. The minute starts again when that work ends, with the exceptions listed below. If nothing else needs the lock, GATTspeed lets go. Both times are fixed. Below, "the minute" means either.

While connected, GATTspeed sends a small keep-alive message every 8 seconds. The lock would otherwise drop a connection that stays quiet for about 10 seconds. These messages don't restart the minute.

Some reads also keep the connection open for the minute. For routine reads, GATTspeed lets go as soon as it finishes. If the minute is already running, a routine read leaves it running until its original end.

| What GATTspeed does | Does it keep the connection afterwards? |
|---|---|
| It sends a lock or unlock command and confirms the result. | Yes |
| It makes a Home Assistant auto-lock attempt or any [later attempt to lock](using-the-lock.md#when-a-lock-does-not-succeed). | Yes |
| It reads the lock when the door opens or closes. | Yes |
| It reads the lock for a person's name, after an [Apple Home broadcast](#apple-home-broadcast) or in response to another change. | Yes |
| It reads the lock when Home Assistant starts or the entry reloads. | No |
| It makes the daily status read or the daylight saving read on a newer-command lock. | No |
| It checks the lock's notification settings. | No |
| It watches for the lock's own timer (the hardware auto-lock) after an unlock, checks a lock with no door contact or checks for a jam. | No |
| It makes the 6-minute read on a newer-command lock with [Cloud Notifications](#cloud-notifications). | No |
| It reads an older-command lock after a missed [Bluetooth broadcast](#bluetooth-broadcast). | No |
| It reads a newer-command lock at the end of the minute. | No |

If your lock has no door contact, GATTspeed checks the lock every 30 seconds while it's already connected. It never connects just for this check.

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

GATTspeed needs [Home Assistant 2026.10 or later](user-guide.md#what-you-need) to hear the timing of each signal. On an older version, the Home Assistant log shows one warning ("Home Assistant's Bluetooth gave no per-advertisement callback ..."). Three things then stop working. GATTspeed can't use an [older-command lock's Bluetooth broadcast feed](#how-home-assistant-hears-changes-the-feeds), make the extra lock try that comes "when Home Assistant hears the lock again" (the timed tries still run), or pass a connection attempt from one radio to the next. [Using the lock](using-the-lock.md) and [the lock's settings](settings.md) explain those retries.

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

An older-command lock sends its whole log in one reply, covering about the last 50 records. A record identifies the slot used for a PIN, fingerprint, eBadge or RFID card. GATTspeed looks up the label for that slot on your Lockly account so you can see its name. [The lock's settings](settings.md#sync-names-from-the-lockly-app) explains how to sync those labels.

An older-command lock can use two [feeds](#how-home-assistant-hears-changes-the-feeds), the **door sensor** and the lock's own **Bluetooth broadcast**. This family has neither Cloud Notifications nor Apple Home.

About twice a second, the lock sends a short Bluetooth signal with the bolt position and its newest record, including the record number, who used the lock and how. GATTspeed listens through Home Assistant's radios without connecting. You don't have to set anything up. The first time GATTspeed hears a readable record after startup, it begins using the broadcast as a feed.

When someone uses a key, a PIN code, a fingerprint or the touch screen at the door, the lock sends two messages a few seconds apart.

1. The first message has the new bolt position but still carries the previous record. You see the new state straight away. If it shows *Locked*, there's nothing on screen to tell you that the state still needs confirmation. Until GATTspeed reads the lock, the Home Assistant auto-lock and the [retries after a lock command](using-the-lock.md#when-a-lock-does-not-succeed) don't count the door as locked when deciding whether to send a lock command. There's no automation event or Logbook entry yet.
2. The second message carries the new record, so GATTspeed knows who used the lock and how. You get the automation event and the Logbook entry. The Logbook entry shows the time GATTspeed heard the first message.

For a Bluetooth command from GATTspeed, the Lockly app, a hub or an eBadge, the lock sends one message with the record. For GATTspeed's own command this usually adds nothing because GATTspeed has already read that record to confirm the command.

If a record number is missing, or the first record after startup differs from the last one GATTspeed knew about, GATTspeed shows the latest bolt position at once. It then connects, reads the log once and lets go as soon as it finishes. Each time it reads the log, it checks the records against the broadcast. If the two disagree, GATTspeed uses log reads and stops using the broadcast until the next restart.

You can see [how long the messages take to arrive](#older-command-locks-1) below.

GATTspeed can use the broadcast on any lock that sends a readable record. If the signal carries no record, only the door sensor and the reads it starts tell GATTspeed about changes.

**Lockly Secure Link hubs.** If you have a Secure Plus, Model 7S, Model 6S or Access Touch Pro, you can use a Lockly Secure Link WiFi Hub or Secure Link with Matter Support to reach it over Wi-Fi from the Lockly app. GATTspeed communicates directly with the lock and never uses the hub or its notifications. Keep your Lockly app: firmware updates and Lockly's own features come through it. If you have a hub, keep it too: the Lockly app uses it to reach the lock when you are away from home.

- When you send a command through the hub from the Lockly app, the hub takes the lock's Bluetooth connection. GATTspeed can't connect or hear the lock's broadcast during that time. The hub holds the connection for about 20 seconds per command. If you send a command from Home Assistant then, GATTspeed keeps trying within the command's 60 seconds.
- While GATTspeed is connected, the hub has to wait, so its phone notification for an unlock comes only after GATTspeed lets go. If the lock is unlocked and then locked by hand in that time, the hub may never send a notification. GATTspeed keeps the lock for at most 60 seconds after its work, 30 seconds on an older-command lock.
- A lock paired to a Secure Link WiFi Hub or Secure Link with Matter Support works with GATTspeed for setup, lock and unlock.

The Vision Zeno and Vision Elite have their own camera hub, which doesn't use the lock's Bluetooth connection.

## How Home Assistant hears changes (the feeds)

When you lock or unlock the door from Home Assistant, GATTspeed knows the result as soon as the [lock answers the command](using-the-lock.md). GATTspeed needs another way to hear about a local operation at the door, such as using a key, PIN code or fingerprint. It also needs one for a remote operation such as sending a command from the Lockly app. The same goes for the lock's own hardware auto-lock.

A **feed** tells Home Assistant about a change it didn't make. Which of the four feeds you can use depends on your lock.

| Feed | Newer-command locks | Older-command locks | What you set up |
|---|---|---|---|
| **Door sensor** | Yes | Yes | Choose your door contact in [the lock's settings](settings.md). |
| **Apple Home broadcast** | The Visage Zeno, Secure Pro Zeno, PIN Genie Pro Zeno and Vision Zeno send it while paired to Apple Home. | No | GATTspeed follows what the lock announces automatically. |
| **Cloud Notifications** | The lock needs its own Wi-Fi set up in the Lockly app. | No | Cloud Notifications are on by default. You can turn them off in [the lock's settings](settings.md). |
| **Bluetooth broadcast** | No (the Visage Zeno's signal carries no record) | Yes | No setup is needed. |

Even if several feeds hear the same change, you get one automation event. The first feed to hear the change sends the event, and the others confirm it. The Logbook entry always comes from the lock's own record of the change. GATTspeed can read that record from the log or hear it in the Bluetooth broadcast. That's why you may see the Logbook entry later than the event.

If your lock has no feed, it has no Logbook and sends no `lockly_gattspeed_event`. GATTspeed would read the history too rarely to keep up. The lock entity still updates when GATTspeed reads the lock during its own commands, while it's connected and, on newer-command locks, once a day.

GATTspeed counts the lock as having a feed as soon as any of the following happens.

- You choose a door contact for the lock.
- The lock reports that it's paired to Apple Home.
- GATTspeed hears a lock status push that changes the bolt position shown. It remembers this across a restart.
- GATTspeed hears one readable Bluetooth broadcast record after Home Assistant starts.

See [the Logbook sensor](using-the-lock.md#the-logbook-sensor) and [the automation event `lockly_gattspeed_event`](automations.md#the-event-lockly_gattspeed_event) for what each shows.

For Cloud Notifications to count as the Logbook's source, **Receive this lock's cloud notifications** must also be on. GATTspeed needs both that setting and a lock status push it has heard.

### Door sensor

If you have a door or window contact fitted to this door and already in Home Assistant, choose it under **Door contact sensor** in [the lock's settings](settings.md). This feed works with both lock families.

The lock can't tell when someone opens the door by hand. The contact can, so GATTspeed uses the movement of the door as a sure sign that someone has used the lock.

1. When the door opens, GATTspeed reads the lock's history. It connects if it needs to. On an older-command lock, it first reads the status if it hasn't already done so on this connection.
2. When the door closes, GATTspeed reads the history again straight away unless the read from opening the door is still running. If the Home Assistant auto-lock is waiting to lock, its command and the check afterwards count as the read for the door closing.

With a door contact, GATTspeed stops its 30-second status reads: the contact tells it when to read. Its other scheduled reads, such as the daily status read, still run.

With a door contact set, GATTspeed also watches for the lock's own [hardware auto-lock](settings.md#the-hardware-auto-lock) to lock the door again after an unlock.

GATTspeed starts a read in response to the door contact at most once every 2 seconds.

The contact itself tells you only whether the door is open or closed. The read it starts gives you the lock state, and the event and Logbook entry tell you who used the lock and how, for example "Mary unlocked by PIN pad". The read also brings a phone notification to each phone in the [Paddock](settings.md#phone-notifications-the-paddock) whose rules it passes.

What you see from this feed depends on whether the door moves and whether GATTspeed can read the lock.

- If the door stays shut, you can turn the key from outside after closing it or press the lock button on the touch screen without the contact hearing anything. GATTspeed hears about the change the next time the door moves or it sends a command. A newer-command lock's daily status read also corrects the state. Another feed can pick up the change sooner if your lock has one.
- If the door moves while GATTspeed is already working with the lock, for example to confirm its own command, that work reads the lock. GATTspeed skips the second read.
- If the lock doesn't answer, GATTspeed tries the read up to four times. If it can't connect at all, it stops and tries again the next time the door moves. You won't see a notice.
- If the contact shows as unknown or unavailable, GATTspeed skips the read and cancels any Home Assistant auto-lock that's waiting.

### Apple Home broadcast

When paired to Apple Home, a Visage Zeno, Secure Pro Zeno, PIN Genie Pro Zeno or Vision Zeno announces every bolt change over Bluetooth so Apple Home can hear it. All four are newer-command locks. GATTspeed hears those announcements too. The feed needs no setup and works only while the lock reports that it's paired. You can see which pairing GATTspeed found on the **Apple Home** page in [the lock's settings](settings.md#apple-home).

Each time the bolt moves, the lock sends a short series of announcements. GATTspeed can hear the announcements but can't read their contents, and they don't say which way the bolt moved.

1. When GATTspeed hears a new series, it changes the state shown in Home Assistant straight away. Locked becomes unlocked, or unlocked becomes locked. It skips this change if the lock status push for the same movement has already arrived or the announcement is for GATTspeed's own command.
2. The new state still needs a read to confirm or correct it. If no read has done that within 60 seconds, GATTspeed requests one. It tries up to three times, a minute apart.

Where you paired the lock determines when GATTspeed can read its history.

- If you paired the lock through HomeKit Device on this Home Assistant installation, there is no hub to wait for. It waits up to one second for the lock status push of the same change. If the push doesn't arrive, or if the new state still needs confirmation, GATTspeed reads the history.
- If you paired the lock to an Apple TV or HomePod, the hub reads the lock after each change. The lock takes [one Bluetooth connection at a time](#how-your-lock-works-with-home-assistant), so GATTspeed lets go at once. It waits until the lock has been quiet for 4 seconds and its broadcast shows it has counted the change, up to a total of 15 seconds. Then it reads the history. If it was connected before the announcement, it connects again.

The regular Apple Home broadcast also includes a change counter. If GATTspeed misses the announcements, it starts a read when it hears that the counter has advanced.

You see the new lock state immediately, before it's confirmed. The read that follows brings the event, the Logbook entry and the phone notification. If Cloud Notifications are on, the lock status push usually sends the event first. The Logbook entry then comes from a later read, as described under Cloud Notifications below.

If you use an Apple Home hub, the Home Assistant auto-lock and the Logbook entry can be late because GATTspeed waits for the hub before reading the lock. You'll see this mentioned in the lock's settings. Pairing the lock through HomeKit Device in Home Assistant avoids that wait.

Older-command locks have no Apple Home broadcast. On locks that do, if three reads in a row prompted by the change counter find nothing new, GATTspeed stops using the counter to start reads for 30 minutes.

### Cloud Notifications

When a newer-command lock has its own Wi-Fi, it tells Lockly's servers each time it locks or unlocks. With **Cloud Notifications** on, GATTspeed listens as another device on your account and hears what the Lockly app on your phone hears. This feed is optional and only listens. Locking and unlocking never go through Lockly's servers.

GATTspeed listens for Cloud Notifications only when all three conditions are met.

- You've set up the lock's own Wi-Fi in the Lockly app. Without it, the lock's settings have no **Cloud Notifications** entry.
- Your Lockly sign-in is saved with the lock.
- **Receive this lock's cloud notifications** is turned on in the lock's settings. It's on by default. If you change it, the change takes effect as soon as you save, without a restart.

GATTspeed listens for two messages from Lockly for each change.

1. When the bolt moves, the lock tells Lockly's server over its own Wi-Fi. Lockly's MQTT server then sends the **lock status push**, and GATTspeed hears it over a listen-only connection to that server. The push says where the bolt is and how it moved, but doesn't name the person. The state in Home Assistant updates as soon as the push arrives. The automation event says how the lock moved and, for a person's entry, waits briefly for their name as described below. The push also confirms GATTspeed's own commands.
2. Lockly's notification is the message you see in the Lockly app on your phone, such as "Front Door is unlocked by Mary". Lockly sends it through Google's FCM server (Firebase Cloud Messaging) to Android phones, and through Apple to iPhones. GATTspeed registers as one more Android phone on your account, so it receives the same notification through Google's FCM server. Home Assistant's notices call this path the Lockly Cloud Notification Server. It supplies only the person's name and never changes the bolt position shown.

If someone uses the PIN pad, a fingerprint, Face ID, an RFID card, an eBadge, Alexa or Google, the lock status push doesn't say who it was. Dispatch, which sends the automation event and the phone notification, waits briefly for a name. A few PIN pad and Fingerprint uses never wait, because the lock records no person for them: a lock pressed on the keypad, for example, or a guest's, staff member's or temporary user's code or fingerprint.

- Lockly's notification usually names the person a fraction of a second after the lock status push. Dispatch can then send the event with the name.
- If there's still no name half a second after the lock status push, GATTspeed reads the lock's history for it, connecting if needed.
- The event waits at most 4 seconds. If there's still no name, Dispatch sends the event once, without one. If Lockly's notification arrives and names nobody, Dispatch sends the event immediately without a name.
- If a phone in the Paddock wants notifications for that method on this lock, Dispatch can wait until the read finishes before sending them, up to 30 seconds.
- Sometimes Lockly's notification comes first. If the lock status push hasn't arrived half a second later, GATTspeed reads the change itself from the history, but only if the notification names someone other than the admin, the state shown differs from the one in the notification and GATTspeed has no command in progress.

Events for a key, the thumbturn, the touchscreen or the Lockly app never wait for a name. Events for an automatic lock also go out straight away. A plain lock or unlock sent by the Lockly app appears under the account admin's name if GATTspeed didn't send it. Other Lockly app actions send an event without a name. "The admin" in Lockly's notification means the account owner. GATTspeed matches other names against [the names synced from the Lockly app](settings.md#sync-names-from-the-lockly-app).

The Logbook entry always comes from the lock's own history. Neither message from Lockly supplies it. GATTspeed reads the record the next time it reads the lock: when the door opens, after its next command, just before it lets go if it's still connected, or when it reads for a person's name.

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

If GATTspeed misses a message, it finds out when it hears the next one. It never reads the lock on a timer to look for missed messages. The lock itself sets the broadcast timing, so GATTspeed can't shorten the delay shown below.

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

These timings are for a Secure Plus Deadbolt. For the door sensor rows, the clock starts when the door opens.

| Feed and action | Lock state | Event | Logbook entry | Phone notification |
|---|---|---|---|---|
| Bluetooth broadcast, key, PIN code, fingerprint, touch screen or hardware auto-lock | The unconfirmed state appears in 5.7 to 9.4 seconds (median 7.5 seconds). | 10.1 to 18.5 seconds (median 12.7 seconds) | With the event | GATTspeed sends it in 10.6 to 18.3 seconds (median 13.6 seconds). |
| Bluetooth broadcast, command from an eBadge or the Lockly app that GATTspeed didn't send | Everything arrives together at about 4.4 seconds. | With the state | With the state | With the event |
| Door sensor, door opens while GATTspeed is disconnected | The read comes 2.5 to 4.1 seconds after opening (median 3.3 seconds). | At the same read | When the broadcast hasn't already brought the Logbook entry, it appears 2.7 to 4.4 seconds after opening (median 3.3 seconds). | With the event |
| Door sensor, door opens while GATTspeed is connected | The read comes about 0.8 seconds after opening. | At the same read | At the same read | With the event |

The two messages from the older-command lock come 2.5 to 6.1 seconds apart (median 5.4 seconds). Almost all of the delay comes from the lock's broadcast. GATTspeed sends the event and adds the Logbook entry as soon as it hears the record.


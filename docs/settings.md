# The lock's settings

## Opening the settings

The gear that opens your lock's settings is part of Home Assistant's Devices & services screen.

Go to **Settings → Devices & services → Lockly GATTspeed** and select the gear beside your lock. The menu is titled **Lockly GATTspeed options**. The entries appear in this order, with some available only for certain locks or settings.

| Menu entry | When you'll see it |
|---|---|
| **Door contact sensor** | This entry is always available. |
| [**Auto-lock**](#auto-lock-the-home-assistant-auto-lock) | You'll see this once you've chosen a [door contact](#door-contact-sensor). |
| **Apple Home** | You'll see this only on Zeno models, which can pair with Apple Home, and only after GATTspeed has reached the lock at least once since Home Assistant started. |
| [**Cloud Notifications**](#cloud-notifications) | You'll see this only if you've set up the lock's own Wi-Fi in the Lockly app. |
| **Sync names from the Lockly app** | This entry is always available. |

For a lock whose Wi-Fi setup GATTspeed doesn't yet know, **Cloud Notifications** appears only after you run **Sync names from the Lockly app** once.

Your changes take effect as soon as you save a page. Saving never drops the lock's Bluetooth connection, and it preserves the settings on the other pages. You don't need to restart or reload anything.

## Door contact sensor

The lock can't tell when someone opens the door by hand. If you have a separate sensor fitted to the door, you can use it as a **door contact**. Open **Door contact sensor** and choose your sensor in the **Door contact** field. You can use any binary sensor with the device class *door*, *opening* or *garage door*.

The hint under the field says "Its own state and history stay exactly as they are; this integration only listens to it." To stop using the contact, clear the field and save.

You'll never see the lock's own door sensor in the list. A lock can report that it has a door sensor even when none is fitted, so its reading can't be trusted. GATTspeed always uses a sensor in Home Assistant to tell whether the door is open or shut.

With a door contact, GATTspeed reads the lock's history once when you open the door. It connects to the lock first if it needs to. When you close the door, GATTspeed reads the history again straight away unless the Home Assistant auto-lock is going to lock the door. Without a door contact, GATTspeed checks the lock's state every 30 seconds, and only while it's connected.

A door contact is one way to give your lock a [Logbook](using-the-lock.md#the-logbook-sensor) and the [automation event `lockly_gattspeed_event`](automations.md#the-event-lockly_gattspeed_event). With a contact, you can also use the Home Assistant auto-lock. If the lock relocks itself after an unlock, Home Assistant can show that change too. See *The hardware auto-lock* below.

GATTspeed looks for a change from open to shut or from shut to open. When Home Assistant starts or you choose a new contact, GATTspeed treats a first report of *open* as the door opening. If the first report is *shut*, GATTspeed doesn't read the lock.

If the contact stops answering and then comes back, GATTspeed takes the last known door position into account. If the door was already shut and the contact reports *shut*, GATTspeed doesn't count that as a movement or read the lock. If the door was open and the contact now reports *shut*, GATTspeed counts that as the door closing.

If the contact stops answering, you'll see its state change to unknown or unavailable. GATTspeed cancels any waiting Home Assistant auto-lock because it can no longer tell whether the door is shut. You won't see a notice.

Changing the door contact takes effect as soon as you save.

| Change | What happens |
|---|---|
| You add a contact where none was set. | GATTspeed stops checking the lock every 30 seconds and reads it when the door moves. |
| You remove the contact. | GATTspeed resumes its 30-second checks and cancels any waiting Home Assistant auto-lock. |
| You switch to another contact. | GATTspeed listens to the new contact. It keeps a waiting Home Assistant auto-lock only if the new contact reports that the door is shut. |

The door contact works the same way on every lock, whether or not you use Apple Home.

## Auto-lock (the Home Assistant auto-lock)

With the **Home Assistant auto-lock**, you choose how long GATTspeed waits after the door contact reports that the door has shut. When the delay ends, GATTspeed sends one lock command. This setting never unlocks the door. The **hardware auto-lock** has its own timer in the lock, which you set in the Lockly app.

Choose a door contact first. Until you do, the menu doesn't offer the Home Assistant auto-lock. If you open the page anyway, you'll see this message.

"The Home Assistant auto-lock needs a door contact, and this lock has none. Choose a door contact first. A delay saved earlier is kept and takes effect again once a contact is set."

Use **Lock the door** to choose when GATTspeed sends the command. The default is **Disabled**.

| Choice | When GATTspeed sends the lock command |
|---|---|
| Disabled | GATTspeed never sends the command. |
| As soon as the door closes | GATTspeed sends the command as soon as the contact reports that the door has shut. |
| 5, 10, 15, 20, 30 or 45 seconds after the door closes | GATTspeed waits the number of seconds you chose. |
| 1 minute, 1 minute 30 seconds, 2 minutes, 3 minutes or 5 minutes after the door closes | GATTspeed waits for the full delay you chose. |

Here's how the Home Assistant auto-lock works.

1. When the door closes, GATTspeed starts the delay. If the contact reports a new close, the delay starts again from that close.
2. If the door reopens during the delay, GATTspeed cancels the Home Assistant auto-lock. Any unlock also cancels it, including one you send from Home Assistant.
3. When the delay ends, GATTspeed checks whether the door still needs locking. It sends nothing if the door is open again or if it already knows the bolt was locked by hand, by the hardware auto-lock or by a command. It also skips the command if someone unlocked the door with the keypad, a key, the Lockly app or Apple Home after the door closed.
4. If the door still needs locking, GATTspeed sends one lock command. Each try is limited to 60 seconds.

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
- You set **Lock the door** to **Disabled**.

If you change the delay while GATTspeed is waiting, it counts the new delay from the time the door closed. If that much time has already passed, GATTspeed sends the lock command straight away.

You may see a warning below the instructions on this page. GATTspeed uses the hardware auto-lock delay it last read from the lock to decide which warning to show.

- If the hardware auto-lock is off, you'll see "The lock's own auto-lock is switched off. Turn it on in the Lockly app, with a delay longer than the one chosen here, so the door still locks if Home Assistant or the Bluetooth link is down."
- If the hardware auto-lock delay is the same as or shorter than your chosen delay, you'll see "The lock's own auto-lock is set to N seconds, which is not longer than the delay chosen here, so the lock will usually get there first and this setting will rarely be the one that acts. Raise it in the Lockly app." The number in place of N is the lock's delay.

You won't see a warning if you chose **Disabled** or if GATTspeed hasn't yet read the lock's settings since Home Assistant started.

The page advises keeping the hardware auto-lock on as a fallback, because the Home Assistant auto-lock "only works while Home Assistant is running and the lock is reachable over Bluetooth".

It suggests choosing **Automation** (*Auto-Detection Locking*) in the Lockly app's auto-lock menu. The lock then locks only when its own door sensor detects that the door has closed. With **Auto lock**, the hardware auto-lock timer starts at each unlock, "which can be before anyone has reached the door, so treat it as a fallback only."

Home Assistant keeps your chosen delay across restarts. If Home Assistant restarts while GATTspeed is still waiting for that delay to end, GATTspeed loses the pending Home Assistant auto-lock. A door left shut and unlocked stays that way until it's opened and closed again or the hardware auto-lock locks it.

If Home Assistant restarts after the delay has ended and GATTspeed has started trying to lock the door, GATTspeed carries on with those tries, but only if the door is still shut, the contact answers, the delay is still set and the last read didn't show the bolt as locked. Otherwise, GATTspeed drops the remaining tries.

A lock paired with Apple Home announces each change in bolt position. If it announces that it just locked, GATTspeed stands the Home Assistant auto-lock down at once. This can happen if the hardware auto-lock locks the door first. If the next read doesn't confirm that the bolt is locked, GATTspeed puts the Home Assistant auto-lock back as it was.

If the lock is paired with an Apple Home hub, GATTspeed waits for the hub, so the lock command can arrive late. See *Apple Home* below.

The Home Assistant auto-lock works the same way on [newer-command locks and older-command locks](user-guide.md#a-supported-lock).

With the delay set to *As soon as the door closes* and Cloud Notifications on, these are the typical times. The times start when the door closes. Each range runs from the 10th to the 90th percentile.

| What happened after the door closed | Range | Median |
|---|---|---|
| The lock answered and showed as locked. | 1.83 to 2.06 seconds | 1.95 seconds |
| The automation event went out. | 2.54 to 3.52 seconds | 2.76 seconds |
| The Logbook entry appeared. | 3.65 to 4.65 seconds | 3.81 seconds |

## The hardware auto-lock

You set the **hardware auto-lock** in the Lockly app. The lock starts its own timer each time it unlocks. GATTspeed never sets the timer or sends its setting to the lock. It reads the lock to see whether it has relocked so that Home Assistant can show **Locked** again.

If you've chosen a door contact, GATTspeed waits until 3 seconds after the lock's own delay should have ended, then reads the lock's history. It reads up to 3 times, 15 seconds apart, and stops as soon as a read shows the bolt is locked. Another unlock starts the wait again. GATTspeed skips these reads if you've chosen **Automation** in the Lockly app, because the lock then has no timer. It also skips them if the hardware auto-lock is off or the lock has jammed.

If you haven't chosen a door contact, GATTspeed checks for a relock only after an unlock sent from Home Assistant. It starts 33 seconds after the unlock, checks every 30 seconds and ends 33 seconds after the lock's own delay. For a 120-second delay, the checks fall 33, 63, 93, 123 and 153 seconds after the unlock. GATTspeed stops at the first check that finds the bolt locked. It skips these checks if the hardware auto-lock is off or it hasn't yet read the delay. It also skips them if someone unlocked the door another way, such as by hand, with a code or fingerprint, or in the Lockly app.

These checks only read the lock. They never lock or unlock the door, and you won't see a notice. If the checks end without finding the bolt locked, Home Assistant continues to show the lock as unlocked.

## Apple Home

Open **Apple Home** to see what pairing GATTspeed detected. There's nothing to switch on or off. GATTspeed follows what the lock reports and acts on the pairing only while the lock says it's paired with Apple Home. When you open the page, you'll see one of these messages.

- "This lock is not paired to Apple Home."
- "This lock is paired to Home Assistant's HomeKit. Nothing to do."
- "This lock is paired to an Apple Home hub (an Apple TV or HomePod). Apple Home talks to the lock only locally, and while the hub is connected Home Assistant waits for it, so the Home Assistant auto-lock and the Logbook can run late. Pairing the lock to Home Assistant's HomeKit instead avoids both."
- "This lock has not been heard yet. Open this page again in a minute."

Below the message, the page explains that the lock announces every change in bolt position over Bluetooth. GATTspeed listens for those announcements. "Nothing is sent to Apple and nothing of Apple's is decrypted: the announcement only says that something changed, and the lock's own history says what." See [how GATTspeed uses the Apple Home broadcast](how-it-works.md#apple-home-broadcast).

Only newer-command locks can pair with Apple Home. If you have an older-command lock, you'll never see this page.

GATTspeed treats the lock as paired with Home Assistant as long as Home Assistant has a [HomeKit Device](how-it-works.md#apple-home-broadcast) entry for the lock that is neither ignored nor disabled. If you move the lock from HomeKit Device to an Apple Home hub, delete or disable that entry. Otherwise, GATTspeed continues to treat Home Assistant as the hub.

## Cloud Notifications

The page has one checkbox. **Receive this lock's cloud notifications** is on by default. When it's on, GATTspeed listens through your Lockly account for the lock status pushes and for the notifications the Lockly app would show on a phone. Together they make up the Cloud Notifications feed. A feed is how Home Assistant hears about a change it didn't make. See [how Cloud Notifications work and what they add](how-it-works.md#cloud-notifications).

Whether you turn Cloud Notifications on or off, locking and unlocking never go through Lockly's servers.

You'll see this page only if you've set up the lock's own Wi-Fi in the Lockly app. If the page is missing, you won't see an explanation on screen. All models known to have their own Wi-Fi are newer-command locks.

For Cloud Notifications to work, the setting must be on, the lock must have a saved Lockly sign-in and its Wi-Fi must be set up.

If two locks on your Lockly account share a name, you'll see this notice at the top of the page for the lock.

"**Another lock on your Lockly account has the same name as this one.** A Lockly notification names a lock only by its name, so Home Assistant cannot tell the two apart and will not say who locked or unlocked this one. Everything else works. To fix it, give each lock its own name in the Lockly app, then run *Sync names from the Lockly app* here."

When you turn on Cloud Notifications and save, GATTspeed subscribes to your account's notifications. It also checks the lock's own notification settings once over Bluetooth. If you see a notice about those settings, see [the fix for "notification settings need a change"](troubleshooting-and-limits.md#the-fix-for-notification-settings-need-a-change).

When you turn off Cloud Notifications and save, GATTspeed stops listening for this lock and clears both of its Cloud Notifications notices. It asks Lockly to stop sending notifications for this lock. If no other lock on the account still uses Cloud Notifications, GATTspeed also removes its registration with Lockly. Its registration with Google's FCM server stays in place but is no longer used.

Everything else keeps working over Bluetooth. If the lock has no door contact, no Apple Home pairing and no Bluetooth broadcast of its history, turning off Cloud Notifications leaves it without a feed. The lock then loses its automation event and its Logbook until it gets another feed. See [which entities your lock has](using-the-lock.md#entities).

## Phone notifications: the Paddock

When a lock locks or unlocks, *Dispatch* sends the automation event, `lockly_gattspeed_event`, for every method, and can notify your household's phones through the Home Assistant app. See [the fields in the `lockly_gattspeed_event` event](automations.md#the-event-lockly_gattspeed_event).

The phones live in the **Lockly GATTspeed Paddock**: one list of your home's phones, shared by all your locks. Each phone has its own rules: which locks, which methods, which people, and whether to notify it only when that phone is away.

### Adding the Paddock

Once you have at least one lock, go to **Settings → Devices & services → Lockly GATTspeed** and select **Add entry**. Choose **Lockly GATTspeed Paddock: your home's phones, for notifications**. There is one Paddock per home. If it already exists, you'll be told so.

### Adding a phone

On the Paddock's row, select **Add phone notifications**. Each phone then shows as its own card on that row. The gear on a phone's card opens the same form with what you saved, without the name. To rename or delete a phone, use the three dots on its card.

| Field | What it does |
|---|---|
| **Name** | The phone's name, for example "Mary's iPhone". Two phones can't share a name. Only when adding a phone. |
| **Send notifications to** | A phone with the Home Assistant app. Leave this empty and the phone gets no notification. One phone's entity can't be used by another phone on the list. |
| **Locks** | Only the locks you tick notify this phone. With none ticked, nothing is sent. A new phone has none ticked, and a lock you add later isn't ticked either. |
| **Notify** | "Only when this phone is away" (the default) or "Always". |
| **This phone is home when** | An entity that tells whether this phone's owner is home: a person, a device tracker, a presence sensor, a toggle (`input_boolean`) or a switch. "Home" or "on" means home. If it can't be read, the notification is sent. You must choose one when Notify is "Only when this phone is away" and the phone has somewhere to send to. |
| **When the door is** | Locked, Unlocked, or both. At least one must be ticked. |
| **Only these methods** | Leave empty for every method. The methods are in the table below. |
| **Only these people** | Leave empty for everyone. The list holds the names synced from Lockly for all your locks, and "No name" for a use that names nobody (the thumbturn, a key, an auto-lock). You can type a name that isn't on the list. |

A phone gets a lock's notification when all of these hold at the moment it is sent: the lock is ticked; the direction is ticked (a jam, or a record that moved no bolt, always passes); the method list is empty or holds the method; the people list is empty or holds the name; and Notify is "Always" or the home entity isn't "home" or "on". Your changes apply from the next notification. Nothing is reloaded.

If you turn off the Paddock with Home Assistant's **Disable**, no phone is notified, and nothing is removed.

**Example.** Mary's iPhone has Front Door and Back Door ticked, "Only when this phone is away" with `Mary home` as its home entity, Unlocked only, PIN pad and Fingerprint, and Sam and Anna. Sam unlocks the Front Door with the PIN pad while Mary is at work: Mary's iPhone gets "Front Door: Sam unlocked by PIN pad". When the Home Assistant auto-lock locks it two minutes later, nothing is sent. Nothing is sent for the Garage Door, which isn't ticked.

If you rename a person in the Lockly app, tick the new name again: the list keeps the name's text.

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

On your phone, the notification title is the lock's name. The text matches the Logbook entry, for example "Mary unlocked by PIN pad". When the person's name is unknown, you'll see just the action, such as "unlocked by hand".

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

## Sync names from the Lockly app

Without names, you'll see numbers in the lock's history. Choose **Sync names from the Lockly app** to have GATTspeed read names from your Lockly account using the sign-in saved with the lock. What you see depends on the kind of lock you have.

| Lock | Which names GATTspeed reads | Message when done |
|---|---|---|
| Newer-command lock | GATTspeed reads the names of the people on the lock, including you, sub-admins and family members. The history shows each person's first name. | "Names updated for {count} people." |
| Older-command lock | GATTspeed reads the labels you see in the Lockly app for the lock's PINs, fingerprints, eBadges and RFID cards. | "Names updated. PINs: {pins}, fingerprints: {fingerprints}, eBadges: {ebadges}, RFID cards: {rfid_cards}." |

If you have an older-command lock, the page refers to people until GATTspeed first reads the lock after Home Assistant starts. Once GATTspeed has read the lock, you'll see the wording about PINs and fingerprints.

Select **Submit** to read the names now. Do this again whenever you add, remove or rename a person, PIN, fingerprint, eBadge or card in the Lockly app. You can edit names only in the Lockly app. Home Assistant has no page for editing them.

Each sync replaces the whole list of names, so a name you've removed from the account drops out. Existing Logbook entries keep the name they showed at the time. If the read fails or returns nobody, your saved list stays as it was.

When you sync, GATTspeed also copies the lock's name from the Lockly app to its card and its two devices in Home Assistant (the lock and its Logbook). If you renamed a card or device in Home Assistant, it keeps the name you gave it. Entity IDs never change. GATTspeed also copies the lock's name when you add the lock and when you sign in again.

During a sync, GATTspeed copies the lock's app name before it reads the list of people.

GATTspeed sends nothing to the lock during a sync. The lock stays connected, and you don't need to reload it.

If the lock has no saved sign-in or Lockly no longer accepts it, the **Sign in to Lockly for names** page asks for your email address and password. It explains how Home Assistant stores your sign-in.

"Your password itself is never saved; Home Assistant keeps your email address and a one-way hash of the password, as the Lockly app does, so next time needs no form."

GATTspeed saves this sign-in for every lock on the same Lockly account.

If GATTspeed can't sync the names, the message on the page tells you why.

| Message | What it means |
|---|---|
| "The lock is not running in Home Assistant right now, so there is nowhere to save the names. Try again once it has started." | The lock is disabled or still starting. |
| "That account signed in, but this lock is not on it." | The lock doesn't belong to the account you signed in with. |
| "That account signed in, but Lockly did not return the list of people for this lock. Try again later." | Lockly didn't send the list of people. |
| "That account signed in, but Lockly did not return the names of this lock's PINs, fingerprints, eBadges and RFID cards. Try again later." | Lockly didn't send the labels for this older-command lock. |
| "Lockly did not accept that email address and password." | Lockly refused the sign-in you entered. |
| "Could not reach the Lockly service. Check your internet connection and try again." | GATTspeed couldn't connect to Lockly. |
| "Lockly no longer accepts the sign-in stored for this lock. Sign in again below." | Lockly refused the saved sign-in. GATTspeed removes it and opens the sign-in form. |

Syncing names never changes the lock's codes. If the lock refuses its codes, see [Notices and troubleshooting](troubleshooting-and-limits.md#notices-and-troubleshooting).

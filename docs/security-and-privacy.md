# Security and privacy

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

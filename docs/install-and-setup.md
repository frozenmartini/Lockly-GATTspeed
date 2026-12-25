# Install and set up

## Install

To install Lockly GATTspeed from the Marketplace, follow these steps.

1. Open the **Marketplace** in Home Assistant and search for **Lockly GATTspeed** under **Browse**.
2. Open the listing and select **Install**.
3. Restart Home Assistant. The integration loads only when Home Assistant restarts.

The Marketplace labels GATTspeed *Made by the community*. The Home Assistant project has neither tested nor reviewed it.

You can also install GATTspeed by copying `custom_components/lockly_gattspeed/` into the `custom_components/` folder in your Home Assistant configuration folder. Restart Home Assistant after you copy it.

Whichever method you use, Home Assistant's **Bluetooth** integration needs to be working.

## Add the lock

Stand near the lock if you can, and close the Lockly app on any nearby phones. The lock accepts only one Bluetooth connection at a time, and GATTspeed needs to connect once to test it during setup.

1. **Find the lock.** Open **Settings → Devices & services**. You can start setup in either of these ways.

   - If your lock appears under *Discovered*, Home Assistant has heard it over Bluetooth. Select **Add**. The next page shows the signal strength and the radio (Bluetooth adapter or ESPHome Bluetooth proxy) that heard the lock. Confirm the page. There are no fields to fill in.
   - You can also select **Add integration → Lockly GATTspeed**. The **Choose a lock** page lists the Lockly locks in range that you haven't added yet. Each lock appears with its Bluetooth address, and the strongest signal comes first. Select your lock. If it doesn't appear, touch its keypad once so it announces itself, then try again.

   A weak signal never stops setup, but a weak Bluetooth signal can drop the connection while the bolt is moving. If the connection fails later, placing an ESPHome Bluetooth proxy near the lock is the usual fix.

2. **Sign in to Lockly.** Enter the email address and password you use in the Lockly app so GATTspeed can read the lock's codes and its names (the people on a newer-command lock, the credential labels on an older-command lock). You can sign in as the **Admin** or a **Sub Admin** whose account has the lock’s master code.

   **Remember my Lockly sign-in** starts unchecked for a new account. Select it to save your email and a reusable password hash for every lock on the account. Your typed password is discarded. The saved hash can sign in to your account, so keep your Home Assistant backups private. Diagnostics omit it. With Remember off, Cloud Notifications keeps using the current session, even after it expires, until Lockly refuses it or no enabled lock on the account has Cloud Notifications on. Change the account’s preference under [Account settings](settings.md#account-settings).

   The lock's codes never expire. Once GATTspeed has them, it can control the lock directly over Bluetooth without using your account.

3. **Choose the home and the lock if GATTspeed asks you to.**

   If your account has **more than one home**, choose which Lockly home to use with Home Assistant when you add your first lock. GATTspeed uses one Lockly home per Home Assistant installation. When you add another lock, you see only locks from the home you chose. If none of the locks on your account belong to that home, you see all of them.

   If you have **more than one lock** to choose from, select the one you're setting up. The lock whose Bluetooth name looks like the closest match appears first. If there's only one lock to choose from, GATTspeed skips this page.

   Both pages warn you if two locks on your account share a name. GATTspeed can’t tell which lock a notification refers to, but it can still update the lock state and check the lock’s own activity log to find out who used it.

   Give each lock a different name in the Lockly app. In Home Assistant, open the [**Logbook** gear](settings.md#logbook) beneath a running lock on that account, turn on **Import names from Lockly** and press **Submit**.

4. **Let GATTspeed test the connection.** It connects to the lock once, tries the codes, reads the lock's status and identifies the model. It saves the entry only if every part of the test succeeds. If the test fails, it saves nothing.

   During that first status read, the lock sets its clock to Home Assistant's time. If GATTspeed can't reach the lock, the connection attempt can take up to a minute before you see "Could not reach the lock".

5. **Setup is done.** You'll see the lock in Home Assistant under its name from the Lockly app. If it has no app name, you'll see its Bluetooth name or its model name. See [which entities GATTspeed creates for the lock](using-the-lock.md#entities).

To add another lock later, start on the Lockly GATTspeed integration page.

1. Select **Add device** at the top of the page.
2. If you see the **Add to Lockly GATTspeed** menu, choose **A Lockly lock**. The other choice is **Paddock: your home's phones, for notifications**. If you've already added the [Paddock](settings.md#phone-notifications-the-paddock), GATTspeed takes you straight to the lock setup steps.

See [how several locks work together](automations.md#several-locks).

## If setup stops

| What you see | What it means and what to do |
|---|---|
| No Lockly locks are in range | Home Assistant hasn't heard any Lockly locks, or you've already added every lock it can hear. Operate the lock once and try again. Check that the lock is within range of your radio. |
| Home Assistant has no Bluetooth adapter or proxy that can make connections | Add a built-in or USB Bluetooth adapter, or place an ESPHome Bluetooth proxy near the lock. If you run Home Assistant in a container, pass the adapter through to the container. GATTspeed checks for a radio that can connect only when you start with **Add integration**. It skips this check when you start from *Discovered*. |
| Could not reach the lock | The lock may be out of range or already connected to something else. It accepts only one connection at a time. Close the Lockly app on any nearby phone and try again. If your account has only one lock, you'll return to the sign-in form and need to type your password again. Otherwise, you'll return to the lock list. |
| Lockly did not accept that email address and password | Check your email address and password in the Lockly app. You'll also see this message if your account has been disabled or deleted. |
| Could not reach the Lockly service | Check Home Assistant's internet connection. GATTspeed also shows this message for any other failure communicating with Lockly. |
| That account signed in, but has no locks with usable codes on it | Your account has no lock, or GATTspeed couldn't read the account's record for the lock. The lock may be registered to a different Lockly account. |
| The lock rejected the codes for that entry | You probably chose a different lock. If your account has several locks, choose another one. You'll also see this message if someone changed the master code on the lock itself. Sign in again to fetch the current code. |
| The codes your account holds for that lock are not in a form this integration can use | Your account's record for the lock is incomplete. Please [send a problem report](troubleshooting-and-limits.md#reporting-a-problem). |
| This lock model is not supported yet: … | Either GATTspeed doesn't support this lock type, or it lists your model but your firmware is outside the supported range. Setup ends here. The message gives the lock type, model and firmware and tells you what the lock needs. For most models it says "it needs <version> or later (update the lock in the Lockly app)". The supported lock types appear at the end of the message. See [What you need](user-guide.md#what-you-need) and [the model list](supported-models.md). |
| This lock is already set up | You can add each lock only once. |

If the Lockly app on a phone is connected to the lock, the lock refuses a second connection.

If the firmware on a listed model changes later, or if GATTspeed can't reach the lock at startup, you'll see the same messages in Home Assistant that you would for a failed entry. Home Assistant retries the entry automatically. See [Notices and troubleshooting](troubleshooting-and-limits.md#notices-and-troubleshooting).

## What Home Assistant keeps

These are some of the details Home Assistant keeps for each lock.

- Home Assistant keeps the lock's Bluetooth address and its codes (the master code, lock identifier and house code).
- If you select [**Remember my Lockly sign-in**](settings.md#account-settings), GATTspeed saves your email address and a reusable password hash for the account. It discards the password you typed. Treat the hash like a password because Lockly accepts it for sign-in. With **Remember my Lockly sign-in** off, GATTspeed can still keep your email address and session token for cloud updates. It doesn’t keep a reusable password hash.
- It keeps the model name from your account, whether the lock has Wi-Fi set up, whether a hub is paired, whether two locks share a name and which Lockly home the lock belongs to.
- It keeps the lock's app name and the names GATTspeed reads from Lockly. On a newer-command lock, these are the names of the people on the lock. On an older-command lock, they are the labels of its PINs, fingerprints, eBadges and RFID cards. If a credential still has its default label, you might see Fingerprint 1 in a Logbook entry. You can type your own name in [**Logbook**](settings.md#logbook). GATTspeed saves it separately from Lockly's name. It also keeps track of where it last read the lock's activity log.

Locks on the same account share a Lockly session token. [Security and privacy](security-and-privacy.md) explains more about what GATTspeed stores and what it sends.

## Removing a lock

1. Open **Settings → Devices & services → Lockly GATTspeed**.
2. Open the three-dot menu on the lock's card and select **Delete**.

[Deleting **Lock** or **Logbook**](settings.md#deleting-a-lock-or-logbook-subentry), the two subentries under the lock's card, doesn't remove the lock.

If you disable the entry instead, Home Assistant keeps everything listed below, including your stored sign-in.

### What removal deletes

- GATTspeed removes the lock's entry, including its codes and settings.
- It deletes the names read from Lockly, the names you typed, the former names, the list of slots seen in records and the saved position in the lock's activity log.
- It deletes the record of which Bluetooth radio connected fastest.
- It clears the lock's [Cloud Notifications](how-it-works.md#cloud-notifications) channel in Home Assistant. When a session token is available, GATTspeed uses it to ask Lockly to remove the channel and unregister the device if that was its last channel. Home Assistant deletes the stored Google registration with the last channel even if remote sign-off fails.
- When you remove the last lock on a Lockly account, GATTspeed deletes the account’s saved sign-in and session.
- If this was the only lock keeping the "Lockly account sign-in stopped working" notice open, GATTspeed clears the notice.

### What removal leaves

- Your [Report Log](troubleshooting-and-limits.md#record-a-report-log) files stay in `<config>/lockly_gattspeed/reports/` with a `README.txt`. Nothing deletes them automatically. You can delete them by hand.
- The registration at Google stays unused. GATTspeed never contacts Google to unregister. If you set up Cloud Notifications again, GATTspeed creates a new registration.
- You keep your Lockly account, the lock in the Lockly app and the lock itself. GATTspeed sends nothing to the lock during removal, so the lock keeps its codes, its people and any Apple Home pairing.
- Other locks on your account keep the shared sign-in token and Cloud Notifications registration. GATTspeed removes only the channel for the lock you deleted.
- If GATTspeed couldn't send the sign-off, a registration stays at Lockly. This can happen if there's no internet connection, there's no stored sign-in or Lockly previously refused the sign-in. You may see an extra device in the Lockly app's device list.

If the lock had a system error or password error notice in the Home Assistant bell, removing the lock leaves that notice open. You may need to dismiss it yourself.

### Adding it again

Follow the [setup steps](#add-the-lock) to add the lock as new. Sign in and choose the home and lock if asked. GATTspeed reads Lockly's names during setup. To import them again, open the [**Logbook** gear](settings.md#logbook) beneath the lock, turn on **Import names from Lockly** and press **Submit**. You'll need to type any names you gave the deleted entry again. Your previous Report Log files are still in the same folder.

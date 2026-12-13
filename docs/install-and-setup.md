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

2. **Sign in to Lockly.** Enter the email address and password you use in the Lockly app so GATTspeed can read the lock's codes and its names (the people on a newer-command lock, the credential labels on an older-command lock).

   GATTspeed never saves your password or writes it to a log. Home Assistant keeps your email address and a one-way hash of your password, the same form the Lockly app keeps, so GATTspeed can sign in again later without asking you. That hash is enough to sign in to your Lockly account, so keep your Home Assistant backups private. The diagnostics download leaves out the hash.

   The lock's codes never expire. Once GATTspeed has them, it can control the lock directly over Bluetooth without using your account.

3. **Choose the home and the lock if GATTspeed asks you to.**

   If your account has **more than one home**, choose which Lockly home to use with Home Assistant when you add your first lock. GATTspeed uses one Lockly home per Home Assistant installation. When you add another lock, you see only locks from the home you chose. If none of the locks on your account belong to that home, you see all of them.

   If you have **more than one lock** to choose from, select the one you're setting up. The lock whose Bluetooth name looks like the closest match appears first. If there's only one lock to choose from, GATTspeed skips this page.

   Both pages warn you if two locks on your account share a name in the Lockly app. Lockly notifications identify a lock only by name, so Home Assistant can't show who locked or unlocked either of those locks. Everything else works. Give each lock its own name in the Lockly app, then open [the lock's settings](settings.md#sync-names-from-the-lockly-app) and select **Sync names from the Lockly app**.

4. **Let GATTspeed test the connection.** It connects to the lock once, tries the codes, reads the lock's status and identifies the model. It saves the entry only if every part of the test succeeds. If the test fails, it saves nothing.

   During that first status read, the lock sets its clock to Home Assistant's time. If GATTspeed can't reach the lock, the connection attempt can take up to a minute before you see "Could not reach the lock".

5. **Setup is done.** You'll see the lock in Home Assistant under its name from the Lockly app. If it has no app name, you'll see its Bluetooth name or its model name. See [which entities GATTspeed creates for the lock](using-the-lock.md#entities).

To add another lock later, select **Add integration** again. Once a lock exists, it shows a menu: **A Lockly lock**, or the **Lockly GATTspeed Paddock**, the list of your home's phones for [phone notifications](settings.md#phone-notifications-the-paddock), until you have added it. See [how several locks work together](automations.md#several-locks).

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
- It keeps your Lockly account email address and password hash. It never stores the password you typed.
- It keeps the model name from your account, whether the lock has Wi-Fi set up, whether a hub is paired, whether two locks share a name and which Lockly home the lock belongs to.
- It keeps the lock's name from the Lockly app and the names GATTspeed shows for who used the lock. On a newer-command lock, these are the names of the people on the lock. On an older-command lock, they are the labels of its PINs, fingerprints, eBadges and RFID cards, read one by one from the Lockly app. A label you never renamed stays as the app made it, so the Logbook shows, for example, Fingerprint 1 as the one who unlocked the door. Rename it in the Lockly app, then use [Sync names from the Lockly app](settings.md#sync-names-from-the-lockly-app). It also keeps track of where GATTspeed last read the lock's activity log.

Home Assistant also stores one Lockly sign-in token per account. [Security and privacy](security-and-privacy.md) explains more about what GATTspeed stores and what it sends.

## Removing a lock

Open **Settings → Devices & services → Lockly GATTspeed**, open the menu for the lock's entry and select **Delete**. If you disable the entry instead, Home Assistant keeps everything listed below, including your stored sign-in.

### What removal deletes

- GATTspeed removes the lock's entry, including its codes and settings.
- It deletes the names of the people on the lock, the credential labels and the saved position in the lock's activity log.
- It deletes the record of which Bluetooth radio connected fastest.
- It removes the lock's [Cloud Notifications](how-it-works.md#cloud-notifications) subscription. GATTspeed uses the stored token to ask Lockly to remove the lock's channel (the sign-off) and never signs in again for this request. If there are no locks left on that device, GATTspeed also deletes the device's registration at Lockly and its own stored copy of the Google registration. Even if the sign-off fails, removal continues.
- When you remove the last lock on your Lockly account, GATTspeed deletes the account's saved sign-in token.
- If this was the only lock keeping the "Lockly account sign-in stopped working" notice open, GATTspeed clears the notice.

### What removal leaves

- Your [Report Log](troubleshooting-and-limits.md#record-a-report-log) files stay in `<config>/lockly_gattspeed/reports/` with a `README.txt`. Nothing deletes them automatically. You can delete them by hand.
- The registration at Google stays unused. GATTspeed never contacts Google to unregister. If you set up Cloud Notifications again, GATTspeed creates a new registration.
- You keep your Lockly account, the lock in the Lockly app and the lock itself. GATTspeed sends nothing to the lock during removal, so the lock keeps its codes, its people and any Apple Home pairing.
- Other locks on your account keep the shared sign-in token and Cloud Notifications registration. GATTspeed removes only the channel for the lock you deleted.
- If GATTspeed couldn't send the sign-off, a registration stays at Lockly. This can happen if there's no internet connection, there's no stored sign-in or Lockly previously refused the sign-in. You may see an extra device in the Lockly app's device list.

If the lock had a system error or password error notice in the Home Assistant bell, removing the lock leaves that notice open. You may need to dismiss it yourself.

### Adding it again

Follow the [setup steps](#add-the-lock) to add the lock as new. Sign in and choose the home and lock if asked. Select **Sync names from the Lockly app** in [the lock's settings](settings.md#sync-names-from-the-lockly-app) to restore the names. Your previous Report Log files are still in the same folder.

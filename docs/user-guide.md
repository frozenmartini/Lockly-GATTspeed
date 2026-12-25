# Lockly GATTspeed user guide

## What it is

Lockly GATTspeed is a Home Assistant integration that lets you lock and unlock your Lockly smart lock **directly over Bluetooth**. GATTspeed sends the command from Home Assistant to your lock without going through Lockly's servers, so you can still lock and unlock the door when your internet is down.

GATTspeed uses your Lockly account in only a few situations.

- When you add a lock, you sign in so GATTspeed can get the lock's codes and the names it shows for who used the lock: the people on a newer-command lock, or the labels of the PINs, fingerprints, eBadges and cards on an older-command lock.
- To update the names for your account, open the [**Logbook** gear](settings.md#logbook), turn on **Import names from Lockly** and press **Submit**. This imports names once. You can also type names without signing in.
- If the lock stops accepting its codes, GATTspeed gets them again. This can happen after you change the lock's master code.
- If your lock has its own Wi-Fi, you can turn on **Receive cloud updates** under [**Cloud feed**](settings.md#cloud-notifications). It’s off by default. The [lock family table](#a-supported-lock) shows which locks support Cloud Notifications. [How Home Assistant hears changes](how-it-works.md#how-home-assistant-hears-changes-the-feeds) explains how they work.

GATTspeed never uses your account to lock or unlock the door. Once you've added the lock, GATTspeed doesn't sign in to Lockly again when Home Assistant starts or reloads. If Cloud Notifications are on, GATTspeed does reopen the listen-only connection to Lockly's MQTT server each time Home Assistant starts. [Security and privacy](security-and-privacy.md) explains how GATTspeed communicates with Lockly.

Lockly does not make, approve or support GATTspeed.

Your lock accepts **one Bluetooth connection at a time**. GATTspeed connects when it needs the lock and lets go again so the Lockly app or Apple Home can use it too. [How your lock works with Home Assistant](how-it-works.md#how-your-lock-works-with-home-assistant) explains how they share the connection and what to expect when you use the Lockly app.

## What you need

### Home Assistant and Bluetooth

You need **Home Assistant 2026.11 or later**.

Home Assistant also needs a Bluetooth radio within range of your lock. You can use the Home Assistant machine's own Bluetooth adapter, a USB Bluetooth adapter or an [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html) placed near the lock. If you use a USB adapter with a container or Docker installation, you need to pass the adapter through to Home Assistant.

GATTspeed chooses a radio that can reach the lock without any setup on your part. If several radios hear the lock, GATTspeed tries up to three at once, starting with the ones that connected fastest before. See [how GATTspeed chooses a radio](how-it-works.md#radios-which-one-carries-the-connection).

A proxy running **ESPHome 2026.10.0 or later** stops trying to connect as soon as GATTspeed tells it to stop. An older proxy still works, but it can stay busy after GATTspeed gives up on a connection, until the attempt times out on the proxy.

<a name="a-lockly-account-that-owns-the-lock"></a>

### A Lockly account with access to the lock

You can sign in as an **Admin** or **Sub Admin** with the email address and password you use in the Lockly app. GATTspeed needs the lock’s master code during setup. If you’re a **Sub Admin**, you’ll see the lock only if your account has that code.

### A supported lock

Lockly locks fall into two families, **newer-command locks** and **older-command locks**. Your lock's family determines how GATTspeed sends it a command and which other features are available.

| Feature | Newer-command locks | Older-command locks |
|---|---|---|
| **Models** | The models in this family are the Visage Zeno Series, Secure Pro Zeno Series, PIN Genie Pro Zeno Series, Vision Zeno Series, Secure Pro Deadbolt (2025) and Secure Pro Latch (2025). | The models in this family are the Secure Plus Deadbolt and Latch codes in the [model list](supported-models.md), Model 7S, Model 6S, Access Touch (also sold as Flex Touch Pro Retrofit), Flex Touch, Access Touch Pro and Vision Elite. |
| **Wi-Fi of its own** | The Visage Zeno, Secure Pro Zeno, PIN Genie Pro Zeno and both 2025 Secure Pro models have their own Wi-Fi. The Vision Zeno is a camera lock with its own camera hub. | These locks have no Wi-Fi of their own. The model list shows which ones can use a Secure Link WiFi Hub or Secure Link with Matter Support for Wi-Fi. |
| **Cloud Notifications** | GATTspeed offers Cloud Notifications when your Lockly account shows that the lock's Wi-Fi is set up. They are optional. | GATTspeed never offers Cloud Notifications for these locks. It hears changes through the lock's own Bluetooth broadcast. |
| **Apple Home** | Only the Visage Zeno, Secure Pro Zeno, PIN Genie Pro Zeno and Vision Zeno support Apple Home. | These locks do not support Apple Home. |
| **Who the lock names in its log** | The lock identifies people by name from your Lockly account. | The lock identifies the PIN, fingerprint, eBadge or card by the label you gave it in the Lockly app. |
| **Before a command** | GATTspeed can send the command without an extra step. | Except on the Vision Elite, GATTspeed first reads the lock's status once per connection to get a one-time value that each command needs. |
| **Firmware** | GATTspeed supports any firmware version. | Most models require a minimum firmware version, and one latch also has a maximum. The model list gives the limits for each model. If your lock's firmware falls outside its range, GATTspeed refuses the lock during setup. |
| **Hub** | These locks use no Secure Link WiFi Hub or Secure Link with Matter Support. | A Secure Link WiFi Hub or Secure Link with Matter Support is optional for every lock in this family except the Vision Elite, which has its own camera hub. |

[How your lock works with Home Assistant](how-it-works.md#how-your-lock-works-with-home-assistant) explains how GATTspeed works with each family. To learn how Home Assistant hears about a change the lock made on its own, see [How Home Assistant hears changes](how-it-works.md#how-home-assistant-hears-changes-the-feeds).

### Model status

You can look up every supported model code, its supported firmware and its status (verified, supported or unsupported) in the model list, [Which Lockly locks work with Lockly GATTspeed](supported-models.md) (`public/docs/supported-models.md`).

The model list gives each model's status. If a model in the list fails, that's a bug, so please report it. The most useful thing you can send is a diagnostics download or a Report Log attached to an issue. [Reporting a problem](troubleshooting-and-limits.md#reporting-a-problem) explains how. GATTspeed can send only the commands on its fixed list, as [Security and privacy](security-and-privacy.md) explains.

- The **Secure Link WiFi Hub and Secure Link with Matter Support** (`PGH200`, `PGH220`, `PGH230`, `PGH260`) work alongside GATTspeed. GATTspeed never communicates with a hub or uses the hub's own notifications.

GATTspeed supports only the locks in the model list. A lock never appears in the list of locks you can add unless its Bluetooth name starts with `PGK`, `PGD` or `LOCKLY` followed by a series code. If the lock appears but GATTspeed doesn't recognize its type, setup stops. [If setup stops](install-and-setup.md#if-setup-stops) explains what you'll see.

**Keep your Lockly app:** firmware updates and Lockly's own features come through it. If you have a hub, keep it too: the Lockly app uses it to reach the lock when you are away from home.

## The pages of this guide

1. [Install and set up](install-and-setup.md) walks you through installing GATTspeed, adding a lock and removing one.
2. [How it works](how-it-works.md) explains how GATTspeed uses the lock's single Bluetooth connection, how it chooses a radio, how the two lock families differ and how Home Assistant hears about changes it didn't make.
3. [Using the lock](using-the-lock.md) shows you how to lock and unlock the door, what the lock entity and other entities show, when GATTspeed retries a command and what the messages and Jammed state mean.
4. [The lock’s settings](settings.md) explains how to choose a door sensor, set the Home Assistant auto-lock delay, check your Apple Home pairing and turn on cloud updates.

   Open the **Lock** gear for these settings. Open the [**Logbook** gear](settings.md#logbook) to turn the Logbook on or off, import names from Lockly or enter your own. [**Account settings**](settings.md#account-settings) is at the top of the Lockly GATTspeed integration page.

   The settings page also explains how Dispatch sends lock activity to automations. In the Paddock, your home’s list of phones, you can choose which notifications each phone gets.

5. [Automations and several locks](automations.md) shows you how to use **Lockly Dispatch Automation**, check who last used a lock and choose one lock among several. It also covers the Logbook sensor and the event fields used by existing automations.
6. [Security and privacy](security-and-privacy.md) explains how GATTspeed protects commands, what Home Assistant stores and what GATTspeed sends to Lockly.
7. [Troubleshooting and limits](troubleshooting-and-limits.md) explains what to do when you see a notice, how to sign in again, how to report a problem and the limits.
8. [Supported models](supported-models.md) lists every supported model with its status (verified, supported or unsupported).

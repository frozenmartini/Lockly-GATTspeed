# Which Lockly locks work with Lockly GATTspeed

Lockly GATTspeed is a Home Assistant integration that lets you lock and unlock your door
**directly over Bluetooth**, even when your internet is down. It uses Home Assistant's Bluetooth
adapter or an ESPHome Bluetooth proxy near the door that extends Home Assistant's Bluetooth reach.
Keep your Lockly app: firmware updates and Lockly's own features come through it. If you have a hub,
keep it too: the Lockly app uses it to reach the lock when you are away from home.

## Find your lock by name

Look for the name on your box or in the Lockly app, such as *Visage Zeno Series*, and find it in the
list below. Each model's **Status** shows whether it is verified or supported:

- **Verified** — GATTspeed has been confirmed working on this model.
- **Supported** — GATTspeed is built for this model and set-up, locking and unlocking should work.

After you add the lock, the diagnostics download in Home Assistant shows the model code your lock reports.

Some boxes carry a different name from the one in the list.

- **Secure Pro Deadbolt Edition 2.0** is the original Secure Pro. Look under **Secure Plus Deadbolt**.
  The box code starts with `PGD728W` and ends with a colour code, as in `PGD728WSN`.
- **Secure Pro Latch Edition 2.0** is the original Secure Pro Latch. Look under **Secure Plus Latch**.
  Its box code starts with `PGD628W` and ends with a colour code, as in `PGD628WSN`.
- **Secure Pro Deadbolt (2025)** is sold as `PGD728WSNE1` or `PGD728WMBE1`.
  **Secure Pro Latch (2025)** is sold as `PGD628WSNE1` or `PGD628WMBE1`.

On these Secure Pro boxes, `W` stands for Secure Pro and `SN` or `MB` identifies the colour.
The `E1` at the end of the 2025 codes means the lock has built-in Wi-Fi. The original kits
have no `E1`: the lock has no built-in Wi-Fi, and a Secure Link hub is in the box.

GATTspeed supports only the locks listed below. The two families, **newer-command locks** and
**older-command locks**, differ in how GATTspeed sends a command and which features you can use.
GATTspeed supports any firmware version on newer-command locks. For an older-command lock, check the firmware
beside your model code. GATTspeed will stop during setup if your version falls outside that range.

## Newer-command locks

These locks take any firmware version. They have their own Wi-Fi, except the Vision Zeno, which is a
camera lock with its own camera hub.

### Lockly Visage Zeno Series

<img src="../protected-assets/drawings/01a-visage-zeno.png" width="240" alt="Lockly Visage Zeno Series">

| | |
|---|---|
| **Model code** | `PGK728WRHK` |
| **Status** | Verified |
| **Battery reading** | Reads the lithium battery level. |
| **How the Lockly app connects** | The lock has its own Wi-Fi. |

### Lockly Secure Pro Zeno Series

<img src="../protected-assets/drawings/08-secure-pro-zeno.png" width="240" alt="Lockly Secure Pro Zeno Series">

| | |
|---|---|
| **Model code** | `PGK728WHK` |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | The lock has its own Wi-Fi. |

### Lockly PIN Genie Pro Zeno Series

<img src="../protected-assets/drawings/07-pin-genie-pro-zeno.png" width="240" alt="Lockly PIN Genie Pro Zeno Series">

| | |
|---|---|
| **Model code** | `PGK7SWHK` |
| **Status** | Verified |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | The lock has its own Wi-Fi. |

### Lockly Secure Pro Deadbolt (2025)

<img src="../protected-assets/drawings/04-secure-pro-deadbolt-2025.png" width="240" alt="Lockly Secure Pro Deadbolt (2025)">

| | |
|---|---|
| **Model code** | `PGD728FG25` |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | The lock has its own Wi-Fi. |

### Lockly Secure Pro Latch (2025)

<img src="../protected-assets/drawings/05-secure-pro-latch-2025.png" width="240" alt="Lockly Secure Pro Latch (2025)">

| | |
|---|---|
| **Model code** | `PGD628FG25` |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | The lock has its own Wi-Fi. |

### Lockly Vision Zeno Series

<img src="../protected-assets/drawings/01b-vision-zeno.png" width="240" alt="Lockly Vision Zeno Series">

| | |
|---|---|
| **Model code** | `PGK798HK` |
| **Status** | Supported |
| **Battery reading** | Reads the lithium battery level. |
| **How the Lockly app connects** | This camera lock uses its own hub. The hub connects without Bluetooth. |

## Older-command locks

The Vision Elite includes the time in its lock command. The other older-command locks read a one-time
value once per Bluetooth connection and include it in each lock or unlock command. All of them use the
older activity log, which takes a single request to read. Check the firmware beside your model code.

### Lockly Secure Plus Deadbolt

<img src="../protected-assets/drawings/02-secure-plus-deadbolt.png" width="240" alt="Lockly Secure Plus Deadbolt">

| | |
|---|---|
| **Model code** | `PGD728` (firmware 1.09.38 or later)<br>`PGD728F` (firmware 1.01.51 or later)<br>`PGD728FN` (firmware 1.01.51 or later)<br>`PGD728N` (firmware 1.09.38 or later)<br>`PGD728FNP` (firmware 1.01.51 or later)<br>`PGD728FNPU` (firmware 1.00.01 or later)<br>`PGD728FNC` (any firmware version)<br>`PGD728FNG3` (any firmware version) |
| **Status** | Verified |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | A Secure Link WiFi Hub or Secure Link with Matter Support lets you use the app away from home. Without one, the app uses Bluetooth only. |

### Lockly Secure Plus Latch

<img src="../protected-assets/drawings/03-secure-plus-latch.png" width="240" alt="Lockly Secure Plus Latch">

| | |
|---|---|
| **Model code** | `PGD628F` (firmware 4.03.01 or later, below 8.00.00)<br>`PGD628` (firmware 1.00.92 or later)<br>`PGD628A` (firmware 1.00.92 or later)<br>`PGD628FN` (firmware 0.00.14 or later)<br>`PGD628FC` (firmware 0.00.21 or later)<br>`PGD628FNC` (any firmware version) |
| **Status** | Verified |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | A Secure Link WiFi Hub or Secure Link with Matter Support lets you use the app away from home. Without one, the app uses Bluetooth only. |

### Lockly Vision Elite

<img src="../protected-assets/drawings/06-vision-elite.png" width="240" alt="Lockly Vision Elite">

| | |
|---|---|
| **Model code** | `PGD798NV` (any firmware version) |
| **Status** | Supported |
| **Battery reading** | Reads the lithium battery level. |
| **How the Lockly app connects** | This camera lock uses its own hub. The hub connects without Bluetooth. |

### Lockly Model 7S

<img src="../protected-assets/drawings/11-model-7s.png" width="240" alt="Lockly Model 7S">

| | |
|---|---|
| **Model code** | `PGD7S` (firmware 1.09.38 or later) |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | A Secure Link WiFi Hub or Secure Link with Matter Support lets you use the app away from home. Without one, the app uses Bluetooth only. |

### Lockly Model 6S

<img src="../protected-assets/drawings/10-model-6s.png" width="240" alt="Lockly Model 6S">

| | |
|---|---|
| **Model code** | `PGD6S` (firmware 1.00.92 or later) |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | A Secure Link WiFi Hub or Secure Link with Matter Support lets you use the app away from home. Without one, the app uses Bluetooth only. |

## Touch locks

The Touch locks are older-command locks too. Find your model number under the drawing that looks
like your lock. The second row is the same lock sold with a Secure Link hub and a wired door sensor
in the box.

### Lockly Flex Touch

<img src="../protected-assets/drawings/09-touch-pgd7y.png" width="240" alt="Lockly Flex Touch">

| | |
|---|---|
| **Lock only** | `PGD7Y`: Flex Touch, Model X |
| **With a Secure Link hub and a wired door sensor in the box** | `PGD7YW`: Access Touch Pro |
| **Firmware** | Any firmware version |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | A Secure Link WiFi Hub or Secure Link with Matter Support lets you use the app away from home. Without one, the app uses Bluetooth only. |

### Lockly Access Touch

<img src="../protected-assets/drawings/12-touch-pgd7a.png" width="240" alt="Lockly Access Touch">

| | |
|---|---|
| **Lock only** | `PGD7A`: Access Touch, Access Touch Retrofit |
| **With a Secure Link hub and a wired door sensor in the box** | `PGD7AW`: Flex Touch Pro, Flex Touch Pro Retrofit |
| **Firmware** | Any firmware version |
| **Status** | Supported |
| **Battery reading** | Estimates the AA battery level from the voltage the lock reports. |
| **How the Lockly app connects** | A Secure Link WiFi Hub or Secure Link with Matter Support lets you use the app away from home. Without one, the app uses Bluetooth only. |

## If you have a Lockly hub

An older-command lock can use a Lockly hub, except the Vision Elite, which comes with its own camera hub.

### Lockly Secure Link WiFi Hub

<img src="../protected-assets/drawings/13a-secure-link-hub.png" width="240" alt="Lockly Secure Link WiFi Hub">

| | |
|---|---|
| **Model code** | `PGH200` · `PGH220` · `PGH230` |
| **Status** | Verified |

### Lockly Secure Link with Matter Support

<img src="../protected-assets/drawings/13b-matter-link-hub.png" width="240" alt="Lockly Secure Link with Matter Support">

| | |
|---|---|
| **Model code** | `PGH260` |
| **Status** | Supported |

You can leave the lock paired to either hub in the Lockly app. Both hubs carry the Secure Link name,
so check the model code on the hub.
GATTspeed sets up, locks and unlocks the lock directly over Bluetooth. It hears changes through
the lock's Bluetooth broadcast. The hub keeps working with the Lockly app. GATTspeed never
communicates with the hub or uses its notifications.

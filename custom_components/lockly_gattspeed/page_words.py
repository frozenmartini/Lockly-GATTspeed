"""The words on the Lock settings pages, which show them as pictures.

A picture's words are drawn from here by the project's picture tool and are its `alt` text too, so a screen reader reads
what the picture shows. When a picture is missing, the page shows the words themselves (`summary_picture`). After any
change here the pictures are drawn again: a picture whose text differs fails the tests. English only.
"""

FOLD_TITLE = "How it works"
SWITCH_LABEL = "Receive cloud updates"
SOURCES_HEADING = "Where updates come from"
COLUMNS = {
    "Lock state": ("Locked or", "Unlocked in", "Home Assistant"),
    "Dispatch": ("Automations", "and phone", "notifications"),
    "Logbook": ("Activity log,", "like the one in", "the Lockly app"),
}
"""What each column of the first page's timetable is, line by line. Drawn under the columns, in one picture with
`SOURCES_HEADING` (owner, 2026-12-24), so the timetable itself stays the same on every page."""

NOT_HEARD = "This lock has not been heard yet. Open this page again in a minute."
"""The Apple Home page's one line while nothing has been heard (rework #39, owner 2026-11-22; kept as it is, owner
2026-12-16). Every other state is told by its timetable and note."""

# The Door sensor page has two sets: "door-broadcast" is for the locks that announce their changes themselves (the
# `0x22` command set). Apple Home has one set for each pairing.

INTRO = {
    "cloud": (
        "GATTspeed receives your lock’s notifications over the internet and updates the lock state in Home "
        "Assistant. Control stays local over Bluetooth."
    ),
    "broadcast": (
        "Home Assistant picks up the updates your lock announces over Bluetooth."
    ),
    "door": (
        "A separate door sensor triggers lock updates and lets you set up the Home Assistant auto-lock."
    ),
    "door-broadcast": (
        "A separate door sensor enables the Home Assistant auto-lock and helps keep the Logbook up to date."
    ),
    "apple-not_paired": (
        "HomeKit pairing lets GATTspeed use your lock’s Apple Home broadcast to predict the new lock state."
    ),
    "apple-home_assistant": (
        "GATTspeed detects the encrypted broadcast your lock sends to Home Assistant’s HomeKit Device integration "
        "and predicts the new lock state."
    ),
    "apple-apple": (
        "GATTspeed detects the encrypted broadcast your lock sends to your Apple Home hub and predicts the new "
        "lock state."
    ),
}
"""The sentence at the top of each second page."""

HOW = {
    "cloud": (
        "Your lock already uses its Wi-Fi connection to send notifications to your phone. The Lockly Cloud "
        "Notification Server pushes them to Home Assistant too.\n\n"
        "GATTspeed listens passively and sends nothing back. Lock and unlock commands go directly to the lock "
        "over Bluetooth."
    ),
    "broadcast": (
        "Home Assistant’s Bluetooth adapters and proxies pick up the updates your lock announces whenever the "
        "bolt moves.\n\n"
        "The broadcast includes the new lock state and activity record. GATTspeed listens passively and uses that "
        "information to update Home Assistant locally."
    ),
    "door": (
        "The sensor triggers an update only when the door opens or closes. GATTspeed then requests the lock’s "
        "activity log over Bluetooth to determine the lock state.\n\n"
        "If you lock or unlock without opening the door, GATTspeed picks up that activity when the door next "
        "opens or Home Assistant sends a command to the lock.\n\n"
        "Once the door closes, the Home Assistant auto-lock sends a lock command after the delay you set."
    ),
    "door-broadcast": (
        "The Home Assistant auto-lock timer starts when the sensor detects that the door has closed. After the "
        "delay you set, GATTspeed sends a lock command over Bluetooth.\n\n"
        "It then requests the lock’s full activity log to confirm the result and add any missed entries to the "
        "Logbook."
    ),
    "apple-not_paired": (
        "A paired lock sends an encrypted Apple Home broadcast whenever the bolt moves. Home Assistant’s "
        "Bluetooth adapters and proxies can detect the signal locally.\n\n"
        "GATTspeed uses the broadcast to trigger an optimistic update without decrypting the message. For "
        "example, if the last known state is Locked, the next state should be Unlocked.\n\n"
        "If needed, GATTspeed also requests the lock’s activity log over Bluetooth to confirm the new state."
    ),
    "apple-home_assistant": (
        "Home Assistant’s Bluetooth adapters and proxies detect the encrypted broadcast your lock sends for the "
        "HomeKit Device integration whenever the bolt moves.\n\n"
        "GATTspeed uses the broadcast to trigger an optimistic update without decrypting the message. For "
        "example, if the last known state is Locked, the next state should be Unlocked.\n\n"
        "If needed, GATTspeed also requests the lock’s activity log over Bluetooth to confirm the new state."
    ),
    "apple-apple": (
        "Home Assistant’s Bluetooth adapters and proxies detect the encrypted broadcast your lock sends for your "
        "Apple Home hub whenever the bolt moves.\n\n"
        "GATTspeed uses the broadcast to trigger an optimistic update without decrypting the message. For "
        "example, if the last known state is Locked, the next state should be Unlocked.\n\n"
        "If needed, GATTspeed also requests the lock’s activity log over Bluetooth to confirm the new state."
    ),
}
"""The text under "How it works", its paragraphs separated by a blank line."""

NOTES = {
    "door-1": (
        "Sensor selected",
        "We strongly advise you to set up the hardware auto-lock in the Lockly app as a fallback in case Home "
        "Assistant can't reach the lock.",
    ),
    "door-0": (
        "No sensor selected",
        "Choose a separate door sensor to get lock updates when the door opens or closes.",
    ),
    "door-0-broadcast": (
        "No sensor selected",
        "Choose a separate door sensor to set up the Home Assistant auto-lock.",
    ),
    "cloud-1": (
        "Cloud feed on",
        "GATTspeed saves your Lockly email address in Home Assistant to receive cloud updates.",
    ),
    "cloud-0": (
        "Cloud feed off",
        "Your lock must be connected to Wi-Fi to use this feed. By turning on the feed, you allow GATTspeed to "
        "save your Lockly email address.",
    ),
    "apple-not_paired": (
        "Not paired",
        "If you choose to pair, we recommend Home Assistant’s HomeKit Device integration. Pairing with an Apple "
        "Home hub enables Apple Home Key but can delay GATTspeed commands.",
    ),
    "apple-home_assistant": (
        "Paired to Home Assistant",
        "Unlike an Apple Home hub, Home Assistant reads the lock state directly from the encrypted broadcast, "
        "leaving the lock’s only Bluetooth connection free for GATTspeed commands. Apple Home Key is unavailable "
        "with this pairing.",
    ),
    "apple-apple": (
        "Paired to an Apple Home hub",
        "After each encrypted broadcast, the hub occupies the lock’s only Bluetooth connection, delaying all "
        "GATTspeed commands, including the Home Assistant auto-lock. If you don’t use Apple Home Key, we "
        "recommend pairing directly with Home Assistant.",
    ),
    "broadcast-on": (
        "Always on",
        "Bluetooth broadcast is built into your lock.",
    ),
}
"""Each state's taped note, under the timetable: its heading and its text."""

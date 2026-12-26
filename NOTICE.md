# Licensing Notice

## MIT-Licensed Materials

All source code in this repository and the text of everything under `docs/` are licensed under the MIT
License. See [`LICENSE`](LICENSE) for the applicable terms.

The project materials excluded from the MIT License are listed below.

## Third-Party Code

Parts of the Cloud Notifications code carry their own licences, quoted in full in the files that
use them:

- `fcm_client.py`, `fcm_register.py`, `fcm_crypto.py` and `fcm_wire.py` are adapted from
  [firebase-messaging](https://github.com/sdb9696/firebase-messaging), MIT License, Copyright (c)
  2017 Matthieu Lemoine and Copyright (c) 2023 Steven Beth.
- `fcm_wire.py` follows message layouts from the Chromium project's `mcs.proto`, `checkin.proto`
  and `android_checkin.proto`, Copyright 2013 and 2014 The Chromium Authors, under the Chromium
  project's BSD-style [licence](https://chromium.googlesource.com/chromium/src/+/main/LICENSE).

## Protected Documentation and Images

The following materials are **not** licensed under the MIT License:

- The repository-root `README.md`
- The Marketplace version of the README, wherever it is kept
- Every image in this repository, wherever it is kept, including everything in
  `custom_components/lockly_gattspeed/brand/`,
  `custom_components/lockly_gattspeed/protected_assets/` and `protected-assets/`

The original project materials within these items are Copyright © 2026 frozenmartini. All rights
reserved.

Release downloads include this notice. There, `brand/` and `protected_assets/` are beside this file.

To the extent the copyright holder owns rights in these materials, permission is granted to
reproduce, display, and make technical copies of them as reasonably necessary to access, install,
use, display, develop, or contribute to the original project, including through GitHub, HACS, and
Home Assistant.

This permission does not grant the right to reuse, republish, or redistribute these materials
as the documentation, branding, logo, artwork, or promotional or presentation materials of a
derivative, independently maintained, or independently distributed project without prior
permission from the copyright holder.

Forking or cloning this repository through ordinary GitHub functionality does not by itself
constitute permission to use these protected materials as the branding or documentation of an
independently maintained or distributed derivative project.

For purposes of this notice, a fork becomes an independently maintained or distributed project
when its maintainer releases, packages, promotes, documents, or supports the modified project for
use separately from contributing changes to the original project. Creating a GitHub fork,
performing personal development or testing, or submitting pull requests does not by itself make a
fork an independent project.

The project claims only the original expression and modifications contributed by its author.
It does not claim third-party product designs, names, trademarks, interface designs, or other
underlying materials that may be depicted or referenced.

Versions before 0.7.0 were published under the MIT License, and copies of files taken from those
versions keep that license. This notice applies from version 0.7.0 on.

## Third-Party Materials

Images that show a Lockly product or reproduce part of the Lockly app or Home Assistant interface
are used for identification and documentation. Lockly, Home Assistant, HACS, and other third-party
names, trademarks, logos, artwork, interfaces, and materials remain the property of their respective
owners and are not claimed under this notice. No additional rights in those third-party materials
are granted here.

Some pictures also contain Roboto, Copyright 2011 Google Inc., which keeps its own license, the
Apache License 2.0. Its full text is in `LICENSE-Roboto.txt`, among the integration's files.

The README's pictures also contain Material Design Icons by Pictogrammers, under the Apache License
2.0.

Lockly and the Lockly product names are trademarks of their respective owner. This project is
unofficial and is not affiliated with, authorised by, or endorsed by Lockly.

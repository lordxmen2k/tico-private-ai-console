# Tico Private AI Console — Enterprise Package Licence Agreement (EULA)

**DRAFT v1.0 — 19 Dec 2026. Not legal advice. Have a lawyer review this before the first invoice.**

Copyright © 2026 Tico Internet LLC. All rights reserved.

This agreement governs the Tico Private AI Console Enterprise package ("the Software"), namely the
console application, its documentation and any update in the version line purchased made available
by the Licensor. Files that carry `SPDX-License-Identifier: Apache-2.0` are governed by the Apache
License 2.0 (`core/LICENSE`) and not by this agreement. The Software is distributed as one
self-contained Enterprise package; there are no separately licensed paid modules, add-ons or plan
tiers.

## 1. Grant

Subject to payment of the one-time licence fee stated in the order, Tico Internet LLC ("Licensor")
grants the Customer a non-exclusive, non-transferable, non-sublicensable, perpetual licence to
install and use the Software for the Customer's internal business purposes, on the machine or
machines and for the number of installations stated in the order, **for the version line
purchased (1.x)**. The list price is **US$15,000 per order** unless the order states otherwise.
The Software is licensed, not sold.

## 2. Every update in the purchased version line included — no subscription

The one-time fee covers the Software and **every update in the version line purchased (1.x)** made
available by the Licensor, at no additional fee. There is no subscription, renewal or maintenance
fee for the purchased version line, and no expiry or grace period for a licence covering that
version line. A future major version line numbered 2.0 or higher is separately licensed and is not
included; its list price is **from US$5,000 per year, renewable annually**, unless a later order
states otherwise. A yearly licence for a later version line expires on the expiry date stated in
that licence. The Licensor is not obliged to release any update or any later version line.

## 3. Offline machine-bound licence — no server dependency

The licence is activated by a signed licence file that the Licensor issues for the machine
fingerprint shown by the Software. The Software verifies the Ed25519 signature, the machine
binding, the version line covered and any expiry date locally, with no network connection and no
contact with the Licensor. The licence file contains only salted hashes of machine identifiers (or
a data-volume identity inside a container, a weaker binding) and never the raw identifiers. The
issuer private key is held by the Licensor outside the Customer's data directory and is never
shipped with the Software; the Software refuses to start if issuer private-key material is found
inside its data directory.

The Software runs entirely on the Customer's machines. Notifications, the security & model watch,
advisory comparison, model source checks, integrity re-checks and updates do not require any Tico
server or online service account, and the Software makes no outbound reporting of licence,
activation or usage data. Advisory lists, provider configuration and model files are supplied by
the Customer or the Customer's own providers. While the machine is unlicensed, the Software serves
only the licence page and its API and refuses every other page and route with a plain reason; the
licence page shows the machine code so the Licensor can issue or reissue a licence for the machine.

The Customer acknowledges that the licence check is an offline honesty mechanism, not tamper-proof
protection: a person who administers the machine and modifies the Software can bypass it. The
Licensor uses no backdoor, override or remote kill switch, and nothing in the Software expires
because the order, a service or the Licensor is unreachable. A licence file for one machine is not
transferable to another machine, except that the Licensor may reissue a licence for a replacement
or changed machine at its discretion.

## 4. Restrictions

The Customer may not: (a) copy, distribute, resell, sublicense, rent or otherwise make the Software
available to any third party; (b) modify, translate, decompile or reverse engineer the Software
except to the extent permitted by applicable law; (c) remove or alter any proprietary notice or the
licence verification; or (d) represent the Software as the Customer's own product. Nothing in this
agreement limits rights the Customer has in files governed by the Apache License 2.0.

## 5. No warranty

THE SOFTWARE IS PROVIDED "AS IS" WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE, AND NON-INFRINGEMENT. The Licensor does not
warrant that the Software or any model will be error-free or uninterrupted, that the security &
model watch will detect every tampered or unsafe file, or that any model is free of malicious code.
The watch reports the properties and owner-supplied data described in the documentation; it is not
a malware scanner or a legal review.

## 6. Limitation of liability

To the maximum extent permitted by law, the Licensor's total liability arising out of or relating
to this agreement is limited to the fees paid by the Customer for the Software in the twelve (12)
months before the claim. The Licensor is not liable for indirect, incidental, special or
consequential damages, or for loss of data, profits or business.

## 7. Term and termination

This agreement is perpetual for the version line purchased unless terminated under this clause. It
terminates if the Customer fails to pay the one-time fee when due or materially breaches it and
fails to cure within 30 days of written notice. On termination the Customer must stop using the
Software; the Customer's rights in Apache-2.0 files are not affected. A yearly licence for a later
version line ends on its expiry date unless a new licence is issued.

## 8. Governing law

Governing law: [to be completed by counsel]. Venue: [to be completed by counsel].

## 9. Contact

Tico Internet LLC — contact@ticointernet.com

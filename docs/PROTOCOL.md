# FiiO UTWS5: observed control protocol (GAIA v3)

Unofficial documentation, neither written nor reviewed by FiiO. The commands and values come from Bluetooth
captures and experiments with a single UTWS5 (2025); names were cross-checked against FiiO's app. Use it at
your own risk: wrong commands can shut the device down or delete all its pairings (see
[Destructive commands](#destructive-commands)).

The source code refers to the section numbers, so they stay fixed and some numbers are missing.
All numbers in frames and payloads are hexadecimal unless noted otherwise.

---

## 1. Device and chips

- **FiiO UTWS5**, a true wireless Bluetooth amplifier with **multipoint** (several hosts at once).
- SoC: **Qualcomm QCC5141** (programmable Kalimba audio DSP, QCC514x family).
- DAC: **AKM AK4332**, one per side.

---

## 2. Transport

- **Bluetooth Classic (BR/EDR), SPP / RFCOMM.** Control does not use BLE/GATT.
- In the captures, GAIA ran on **RFCOMM DLCI 2 = server channel 1**.
- Android: `BluetoothSocket` with the standard **SPP UUID** `00001101-0000-1000-8000-00805F9B34FB`
  (`createRfcommSocketToServiceRecord`, Android finds the channel via SDP).
  Fallback: `createInsecureRfcommSocketToServiceRecord`.
- Linux: a direct RFCOMM connection to **channel 1** works.
- **The GAIA channel accepts a single client**, even across several hosts (multipoint): the client that
  connects first keeps control. Tested with a phone and a PC at the same time. While the second app was
  being used, the whole Bluetooth connection of the PC dropped several times (not just the control
  channel) and came back on its own.

---

## 3. Frame format (GAIA v3)

```
Byte 0  : 0xFF          SOF (start of frame)
Byte 1  : 0x03          version (3)   [the handshake frame uses 0x01]
Byte 2  : flags         always 0x00 in the captures (no checksum)
Byte 3  : payload_len   length of the payload
Byte 4-5: vendor_id     big-endian. 0x000A = standard GAIA (CSR/Qualcomm), 0x001D = FiiO
Byte 6-7: command_id    big-endian
Byte 8+ : payload       payload_len bytes
```

- No checksum (flags = 0) and no other length or CRC fields.
- One RFCOMM read can contain several GAIA frames, or only part of one.

### Command scheme (FiiO vendor 0x001D)

- Request  = `CC<id>` (host → device). Usually without payload = GET, with payload = SET.
- Response = `CD<id>` (device → host). A SET is acknowledged with an empty `CD<id>`.
- Error    = response with bit `0x0080` set in the command, e.g. `CD99` for `CC19`
  (happens, among other cases, when a required argument is missing).
- **Notification** = unsolicited `CD<id>` from the device (e.g. after a button press).

### Initial handshake (once per connection)

```
OUT  ff 01 00 00 00 0a 00 05          # GAIA v1, vendor 000A, cmd 0005 (get API version)
IN   ff 03 00 01 00 0a 80 05 01       # device answers in v3, ack 8005, payload 01
```

Everything after that is v3 with vendor 001D.

### ⚠️ Ready check: a successful handshake does not mean "ready"

The GAIA core answers the handshake, while a separate feature handler answers the FiiO commands
(vendor 001D). That handler can hang while the core keeps answering `8005 01`. Observed once: after
turning the amplifier off and reconnecting quickly, the core answered but no `CCxx` command did. Only
the charging case (= a restart) fixed it.

Rules for every client:

1. After the handshake, send `cc05` (battery, harmless).
2. Treat the device as ready only once `cd05` comes back. Try up to 3 times, about 1 s each.
3. If nothing comes back, **send nothing else**. Tell the user that the amplifier does not respond and
   should go into the charging case for a moment, close the connection, and try again on the next ACL
   connection. In particular, restore the ambient level (`cc24`) only after a successful ready check.
4. Optional during a session: if a GET stays unanswered, run the same check again instead of sending
   more commands into a dead channel.

### Linux: `EBUSY` (errno 16) on RFCOMM connect

This comes from the **local** kernel, not from the amplifier: the computer still has an RFCOMM DLC for
the same channel. Usually it is your own connection that was just closed and is still being torn down
(close, then immediately reconnect), or another local program. Fix: retry the connect for a short time
on errno 16 (e.g. 8 × 0.5 s).

---

## 4. Ambient level ("leakthrough")

| Action | Frame |
|---|---|
| Set level (N = `00`..`10`) | `OUT ff 03 00 01 00 1d cc 24 <N>` |
| Acknowledgement | `IN  ff 03 00 00 00 1d cd 24` (empty) |
| Get level | `OUT ff 03 00 00 00 1d cc 25` |
| Response | `IN  ff 03 00 01 00 1d cd 25 <N>` |
| Notification on button press | `IN  ff 03 00 01 00 1d cd 25 <N>` (unsolicited) |

- **`cc24` = SET level, `cc25` = GET level.**
- Range **0..16** (`00`..`10`). `00` = off, `10` = maximum. The device clamps higher values to `10`.
- Higher values are always louder, audibly well beyond the official +5 dB.
- The **hardware button** (button scheme 3, left side 3×) sets the middle level `08`.
- **Not persistent:** after a power cycle or a stay in the case, the level is back at `08`. An app has
  to set the desired level again after every connection.

---

## 5. Command table (from captures)

Confidence: ✓ confirmed, ~ plausible, ? unknown. "Example" is a value seen on the test device.

| GET | SET | Example | Meaning | Conf. |
|---|---|---|---|---|
| `cc02` | `cc01` | `01` | DAC low-pass filter, 0–3 (section 13) | ✓ |
| `cc05` | – | `61 64` | Battery L/R in % (`61` = 97, `64` = 100) | ✓ |
| `cc0b` | `cc0a` | – | L/R balance: `<side: 00 = L, 01 = R> <dB: 00-0c>`, center = 0 dB. Raises one side, does not lower the other | ✓ |
| `cc0d` | `cc0c` | `0f` | Media volume | ~ |
| `cc0f` | `cc0e` | `13` | Volume of prompts and tones, persistent | ✓ |
| `cc11` | `cc10` | `14` | Call volume, persistent | ✓ |
| `cc13` | `cc12` | `0f` | Automatic power-off in minutes, `00`..`1e` (`00` = off, `0f` = 15, `1e` = 30) | ✓ |
| `cc15` | do not write | `03` | Button control scheme (see below) | ✓ |
| `cc17` | `cc16` | `01` | EQ on/off (`01` / `00`) | ✓ |
| `cc19` | `cc18` | see below | One PEQ band: gain, frequency, Q, filter type | ✓ |
| `cc1b` | `cc1a` | `08` | Active EQ preset, 0–9 (section 11) | ✓ |
| `cc1d` | `cc1c` | `01` | Voice prompt language (`01` = English, `02` = Chinese) | ✓ |
| `cc1f` | `cc1e` | `01` | Status LEDs on/off (`01` / `00`) | ✓ |
| `cc21` | – | "FIIO UTWS5" | Device name, prefixed with `ff 0a`, split across two frames | ✓ |
| `cc23` | – | `00` | ? | ? |
| `cc25` | `cc24` | `08` | Ambient level (section 4) | ✓ |
| `cc27` | – | `00` | ? | ? |
| `cc29` | `cc28` | `04 01` | Bitmask of **enabled** extra codecs, plus one unknown byte (section 12) | ✓ |
| `cc2a` | – | `0a` | **A2DP codec currently in use**, also sent as a notification (section 12) | ✓ |
| `cc2c` | `cc2b` | `01 ff88` | EQ master gain of a user slot (see below) | ✓ |
| `cc2e` | – | `4f` | Bitmask of **supported** extra codecs (`4f` = all five) | ✓ |
| `cc2f` | `cc30` | "UserEq1" | Name of a user preset, needs `<slot>` (section 13) | ✓ |
| `cc7f` | – | `53 28 e2` | ? | ? |

The maximum of the three volume settings is not confirmed. The highest value seen in a capture is `14`.

### PEQ bands (`cc18` / `cc19`)

```
SET  cc18 <slot:1> <band:1> <gain:int16 BE> <freq:uint16 BE> <q:uint16 BE> <filter:1>
GET  cc19 <slot:1> <band:1>     → response with the same 9-byte layout
```

- slot: `00` = UserEq1, `01` = UserEq2, `02` = UserEq3. This is a different index than in `cc1a`
  (section 11).
- band: `00`..`09` (ten bands).
- gain: signed, in steps of 0.1 dB, range ±120 (= ±12.0 dB). +12 dB = `0078`, −12 dB = `ff88`.
- freq: plain Hz (e.g. 50 Hz = `0032`).
- q: value × 100 (0.25 = `0019`, 0.50 = `0032`, 1.41 = `008d`).
- filter: `00` = peak/bell, `01` = low shelf, `02` = high shelf.

Example, UserEq2, band 0 → +12 dB / 50 Hz / Q 0.5 / peak:
`ff 03 00 09 00 1d cc 18 01 00 00 78 00 32 00 32 00`

Example of a `cd19` payload: `01 00 00 5a 00 2d 00 19 00` = UserEq2, band 0, +9.0 dB, 45 Hz, Q 0.25, peak.

### EQ master gain (`cc2b` / `cc2c`)

```
SET  cc2b <slot:1> <gain:int16 BE, 0.1 dB>     e.g. 01 ff88 = −12 dB for UserEq2
GET  cc2c <slot:1>
```

### Destructive commands

| Command | Payload | Function | Behavior in the captures |
|---|---|---|---|
| `cc09` | `03` | **Shut down** | Responds with an empty `cd09`, disconnects about 2 s later and turns off. |
| `cc07` | – (empty) | **Reset pairing** | Responds with an empty `cd07`. The connection drops about 6 s later and the device has to be paired again. |

⚠️ Send both only after the user has explicitly confirmed, never automatically. `cc07` clears the whole
pairing list, so **every** host has to pair again.

### Button scheme

`cc15` reads the button control scheme. The hardware button for ambient mode (left side 3×) only works
with scheme `03`. The apps in this project read this value and never write it.

### ⚠️ Warning: never scan command IDs

Do not assume that a frame without payload only reads something. `cc07` without payload deletes all
pairings, and `cc01` and `cc09` trigger actions as well. Use only the known IDs.

---

## 9. Reference: raw frames from a capture

```
OUT ff010000000a0005                        init (get API version)
IN  ff030001000a800501                      init ack
OUT ff030000001dcc21                        get device name
IN  ff03000a001dcd21 ff0a4649494f20555457   "..FIIO UTW"
IN  ff030003001dcd21 5335ff                 "S5."
OUT ff030001001dcc24 10                     set ambient level = 16
IN  ff030000001dcd24                        ack (empty)
OUT ff030000001dcc25                        get ambient level
IN  ff030001001dcd25 10                     = 16
IN  ff030001001dcd25 08                     unsolicited (button → 8)
IN  ff030001001dcd25 00                     unsolicited (button → off)
```

---

## 11. EQ presets and slots (confirmed on the device)

**Select the active preset:** `cc1a` SET / `cc1b` GET, 1 byte, value 0..9:

| 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|
| Jazz | Pop | Rock | Dance | R&B | Classical | Hip-Hop | UserEq1 | UserEq2 | UserEq3 |

The built-in presets (0..6) can only be selected, their bands are fixed. Only the three user slots can be
edited.

**The slot byte counts differently than `cc1a`.** It is used by `cc18`, `cc19`, `cc2b`, `cc2c`, `cc2f` and
`cc30`:

- `00` = UserEq1
- `01` = UserEq2
- `02` = UserEq3

The device stores the slots itself, so it is the shared source of truth for all clients.

---

## 12. Codec selection

| Command | Direction | Payload | Meaning |
|---|---|---|---|
| `cc28` | SET | `<mask>` | Set the enabled extra codecs. Responds with an empty `cd28`, then **the amplifier restarts about 0.5 s later** (disconnect reason 0x13, reconnects after 11–15 s). |
| `cc29` | GET | → `<mask> <byte2>` | Get the enabled extra codecs |
| `cc2e` | GET | → `<mask>` | Get the extra codecs supported by the device (`4f`) |
| `cc2a` | GET / notification | → `<codec>` | A2DP codec negotiated right now |

**Bitmask (`cc28` / `cc29` / `cc2e`).** SBC is always enabled and has no bit.

| Bit | Value | Codec |
|---|---|---|
| 0 | `01` | aptX Adaptive |
| 1 | `02` | AAC |
| 2 | `04` | LDAC |
| 3 | `08` | aptX |
| 6 | `40` | LHDC |

Confirmed by writing `00` (all off) → `40` → `08` → `04` → `02` → `01` → `4f` (all) and reading each value
back with `cc29` after the reconnect. Bits 4, 5 and 7 are unused, do not set them.

**Active codec (`cc2a`):** `00` = no A2DP stream configured yet, `01` = SBC, `03` = AAC, `05` = aptX,
`0a` = LDAC. The values for aptX Adaptive and LHDC are unknown: with only one of them enabled, the test
phone negotiated SBC (`01`) in both cases. Right after connecting, the answer is often `00`, followed
shortly by an unsolicited `cd2a <codec>`.

**Open question:** the meaning of the second byte of `cc29`.

**For apps:** build the list from `cc2e` (supported) and `cc29` (enabled). Write `cc28` only after asking the
user, because the amplifier restarts. Then wait for the reconnect and the ready check, and read `cc29`
back. Show the active codec from `cc2a` and listen for `cd2a` notifications.

---

## 13. Preset names and DAC filter

### Renaming a user preset

| Command | Direction | Payload | Meaning |
|---|---|---|---|
| `cc30` | SET | `<slot: 0-2> <name>` | Set the name. Responds with an empty `cd30`, no restart. |
| `cc2f` | GET | `<slot: 0-2>` → `<slot> <name>` | Get the name |

Example: `cc30 02 48 65 78 61 20 43 72 69` names slot 2 "Hexa Cri".

- **The name field has 8 bytes. The limit is in the firmware** (tested on the device): a 9-character name
  ("Hexa Crix") is acknowledged with `cd30`, but only 8 characters are stored. The neighboring slots are
  not affected. FiiO's own app does not allow more than 8 either.
- **C string semantics:** the name ends at the first `00`, and the rest of the field is filled with `00`.
  Test: `cc30 02 41 00 42 ff 80 01 7f 43` → reads back as `02 41 00 00 00 00 00 00 00`. Shorter names
  are therefore fine, with or without padding. When reading, parse up to the first `00` or the end of
  the payload. An 8-character name has no terminator.
- **All bytes except `00` are stored unchanged** (tested on the device): `cc30 02 41 ff 80 01 7f 0a e9 42`
  reads back identically. The field therefore holds 8 bytes with 255 possible values each, which is
  enough to store longer names in packed form (section 14). Plain names of up to 8 characters stay ASCII.

The names are stored in the amplifier and every client reads them with `cc2f`, so no sync is needed.

### DAC low-pass filter (AK4332)

| Command | Direction | Payload |
|---|---|---|
| `cc01` | SET | `<filter: 0-3>`, responds with an empty `cd01`, no restart |
| `cc02` | GET | → `<filter>` |

| Value | Filter |
|---|---|
| `00` | Sharp Roll-Off |
| `01` | Slow Roll-Off |
| `02` | Short Delay Sharp Roll-Off |
| `03` | Short Delay Slow Roll-Off |

Confirmed by writing 00 → 01 → 02 → 03 in exactly this order and reading the first three back with `cc02`.
The value before the test was `01`. Never send `cc01` without a payload.

### Which ID reads and which one writes

Usually SET is even and GET is SET + 1. The exceptions are `cc01`/`cc02` (SET/GET), `cc2b`/`cc2c`
(SET/GET), `cc2f`/`cc30` (GET/SET) and the actions `cc07` and `cc09`. Clients should use a fixed table, not
a rule.

---

## 14. Long preset names ("NameExt2"): UserEq3 as a name store

This is a convention of this project, not a feature of the firmware.

**Goal:** store complete AutoEq names including the measurement rig ("Truthear Hexa - 711 in-ear") in the
amplifier, without syncing the clients. UserEq3 (slot 2) is never activated and serves as storage for
UserEq1 and UserEq2.

**Confirmed on the device:** reading and writing UserEq3 does not activate it. Clients read the state again
after every connection and verify writes by reading them back.

### Files (binding for all clients)

- `nameext2_dict.json` (included in both apps): a **frozen** dictionary, a JSON array of 11,077 strings where
  the order is the index. Never change it. A new list would need a new marker ("NameExt3").
- Test vectors: `desktop/tests/data/nameext2_testvectors.json`.

The dictionary, the decoder and the layout are binding. Encoders may differ as long as the decoder restores
the exact text.

### Text codec (byte stream without `00`)

| Byte | Meaning |
|---|---|
| `20`–`7E` | literal ASCII character |
| `01`–`04`, then n bytes | one raw UTF-8 character with n bytes |
| `80`–`EF` | dictionary entry `D[b − 0x80]` (0–111) |
| prefix P, then x (`01`–`FF`) | entry `D[112 + p·255 + (x − 1)]`; P = `F0`–`FF` → p = P − 0xF0 (0–15); P = `05`–`1F` → p = 16 + P − 0x05 (16–42) |
| `00`, `7F` | never occur in the stream |

Reference encoder: the shortest split, found by dynamic programming from the end. At each position, use
either a literal character or a dictionary entry of any length (even a single character, e.g. an umlaut). If
the stream does not fit into 26 bytes, remove the last character, remove trailing spaces and hyphens, and
try again.

### Layout in the amplifier

- **Marker:** the name of slot 2 is `NameExt2`. The scheme applies only in that case.
- **Short name** (≤ 8 bytes of UTF-8, first byte ≠ `7F`): plain text in the slot's own name field (`cc30`).
  FiiO's own app shows it normally.
- **Long name:** a stream of up to 26 bytes.
  - Name field of the slot = `7F` + stream[0:7], padded with `00`.
  - If the stream has 7 bytes or more (name field full), stream[7:26] goes into 5 bands of slot 2:
    slot 0 → bands 0–4, slot 1 → bands 5–9. If it is shorter, the bands are neither written nor read.
- **Bands:** the 19 bytes (padded with `00`) form one 152-bit number X (big-endian). It is split into
  5 chunks of 31 bits, with the most significant chunk in the first band:

```
c_i    = (X >> (31 * (4 - i))) & 0x7FFFFFFF      # i = 0..4
freq   = 20 + (c >> 17)                          # 14 bits → 20 … 16403 Hz
q*100  = 25 + ((c >> 8) & 0x1FF)                 #  9 bits → Q 0.25 … 5.36
r      = c & 0xFF
filter = r // 121                                # 0 peak, 1 low shelf, 2 high shelf
gain   = -(r % 121)                              # 0 … −12.0 dB in 0.1 dB steps, never positive
```

Write with `cc18 <02> <band> <gain:int16> <freq:u16> <q:u16> <filter>`, read with `cc19 <02> <band>`.
All values are valid EQ settings without any boost. Should UserEq3 ever be activated, it sounds wrong but
never louder.

### Reading

1. Name of slot 2 ≠ `NameExt2` → the scheme is inactive and the name fields are plain text.
2. Read the name field of the slot (up to the first `00`). First byte ≠ `7F` → plain text.
3. Otherwise the stream is the name field from byte 1 on. If the name field is 8 bytes long, read the
   5 bands, convert them back (check the ranges: freq 20–16403, q 25–536, filter 0–2, gain −120–0,
   r ≤ 255, X < 2^152) and append the bytes up to the first `00`.
4. Decode the stream. On a range or decoding error, treat the name as unreadable and show the raw name
   field.

If someone renames the slot in FiiO's own app, the field contains plain text without `7F` again, and the old
band values are ignored.

### Writing

1. Short → `cc30` with plain text. Long → build the stream (shorten it if necessary), send `cc30` with the
   `7F` header and, if the stream has 7 bytes or more, write the 5 bands (pause about 150 ms per band).
2. Read everything back and compare it with the text that was stored.

### Setting it up (once, after asking the user)

The active preset must not be 9. Set all 10 bands of slot 2 to `gain 0, 20 Hz, Q 0.25, peak`, then rename
slot 2 to `NameExt2`.

If the marker is still `NameExt1`, read the old long names first and write them in the new format afterwards.
To read NameExt1: header = 8 bytes of plain text, then 5 bands with gain 0 and 24 bits each,
`v = ((freq−20)<<10) | ((q−25)<<1) | filter`. The resulting 15 bytes are `crc8(header)` + 14 bytes of remaining
text (crc8: polynomial 0x07, initial value 0).

### Rules for apps

- Never activate UserEq3 (do not send `cc1a 09`), do not offer it as a preset, do not let the user rename it
  and do not show its bands in the EQ editor. Preset list: 7 built-in + UserEq1/2.
- When importing from AutoEq, build the name as "<model> - <rig>" (rig = second path component in the AutoEq
  structure, e.g. `711 in-ear`). This form is the shortest in the dictionary.
- For custom names, check the length while typing (stream ≤ 26 bytes) and show what will be stored if the
  name has to be shortened.
- Without the scheme, use plain names (8 bytes) and offer to set it up.

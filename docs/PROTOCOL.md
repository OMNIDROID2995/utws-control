# FiiO UTWS5: beobachtetes Steuerprotokoll (GAIA v3)

Inoffizielle Dokumentation, nicht von FiiO stammend oder geprüft. Alle Angaben beruhen auf
Bluetooth-Mitschnitten und Versuchen am eigenen Gerät. Nutzung auf eigene Gefahr: Falsche Befehle
können das Gerät zurücksetzen (siehe Abschnitt 5).

Der Quelltext verweist auf die Abschnittsnummern; nicht jede Nummer ist belegt.

---

## 1. Gerät & Chip

- **FiiO UTWS5** (TWS-Bluetooth-Adapter), unterstützt **Multipoint** (mehrere Hosts gleichzeitig).
- SoC: **Qualcomm QCC5141** (programmierbarer Kalimba-Audio-DSP, QCC514x-Familie).
- DAC: **AKM AK4332** (unabhängig pro Seite).
---

## 2. Transport

- **Bluetooth Classic (BR/EDR), SPP / RFCOMM.** Kein BLE/GATT für die Steuerung.
- Im Mitschnitt lief GAIA auf **RFCOMM DLCI 2 = Server-Channel 1**.
- Für Android: `BluetoothSocket` per Standard-**SPP-UUID**
  `00001101-0000-1000-8000-00805F9B34FB` (`createRfcommSocketToServiceRecord`,
  Android findet den Channel per SDP). Fallback: `createInsecureRfcommSocketToServiceRecord`.
  Unter Linux funktionierte direkter RFCOMM-Connect auf **Channel 1**.
- **GAIA-Kanal ist Single-Client**, auch über mehrere Hosts hinweg (Multipoint): Wer sich zuerst verbindet,
  behält die Kontrolle. Mit Telefon und PC gleichzeitig getestet. Beim Bedienen der zweiten App
  brach am PC mehrmals die gesamte Bluetooth-Verbindung ab (nicht nur der Steuerkanal) und kam von selbst wieder.

---

## 3. Frame-Format (GAIA v3)

```
Byte 0 : 0xFF            SOF (Start of Frame)
Byte 1 : 0x03            Version (3)   [Handshake-Frame nutzt 0x01]
Byte 2 : flags           beobachtet immer 0x00 (kein Checksum)
Byte 3 : payload_len     Länge der Nutzdaten
Byte 4-5: vendor_id      Big-Endian. 0x000A = Standard-GAIA(CSR/Qualcomm), 0x001D = FiiO
Byte 6-7: command_id     Big-Endian
Byte 8+: payload         payload_len Bytes
```

- Kein Checksum (flags=0). Keine Längen-/CRC-Felder darüber hinaus.
- Ein RFCOMM-Infofeld kann mehrere GAIA-Frames hintereinander enthalten.

### Befehls-Schema (FiiO-Vendor 0x001D)

- Request  = `CC<id>` (Host → Gerät). Ohne Payload = GET, mit Payload = SET.
- Response = `CD<id>` (Gerät → App). SET wird mit leerer `CD<id>` quittiert.
- Fehler   = Response mit gesetztem Bit `0x0080` im command, z. B. `CD99` für `CC19`
  (passiert u. a., wenn ein nötiges Argument fehlt).
- **Notification** = unaufgefordertes `CD<id>` vom Gerät (z. B. bei Knopfdruck).

### Init-Handshake (einmal nach Verbindungsaufbau)

```
OUT  ff 01 00 00 00 0a 00 05          # GAIA v1, vendor 000A, cmd 0005 (Get API version)
IN   ff 03 00 01 00 0a 80 05 01       # Gerät antwortet v3, ack 8005, payload 01
```

Danach läuft alles als v3 / vendor 001D.

### ⚠️ Ready-Check: Handshake-OK heißt nicht „bereit"
Der Handshake wird vom GAIA-Kern beantwortet, die FiiO-Befehle (vendor 001D) von einem
eigenen Feature-Handler. Der kann hängen, während der Kern weiter `8005 01` antwortet.
Beobachtet: Nach einem Ausschalten und schnellen Wiederverbinden antwortete der Kern, aber kein
`CCxx`-Befehl mehr. Erst die Ladeschale (= Neustart) hat es behoben.

Regel für jeden Client:
1. Nach dem Handshake `cc05` (Akku, harmlos) senden.
2. Erst wenn `cd05` zurückkommt, gilt das Gerät als bereit. Bis zu 3 Versuche à ~1 s.
3. Kommt nichts: **nichts weiter senden**, Hinweis anzeigen („Hörer reagiert nicht,
   kurz in die Ladeschale legen"), Verbindung schließen, beim nächsten ACL-Connect neu
   versuchen. Insbesondere Auto-Reapply (cc24) erst nach bestandenem Ready-Check.
4. Optional während der Sitzung: bleibt eine Antwort auf ein GET aus, denselben Check
   erneut fahren statt weiter Befehle in den toten Kanal zu schicken.

### Linux: `EBUSY` (Errno 16) beim RFCOMM-Connect
Kommt vom **lokalen** Kernel, nicht vom Hörer: auf dem Rechner existiert noch ein
RFCOMM-DLC für denselben Kanal, typischerweise die eigene, gerade geschlossene
Verbindung, deren Abbau noch läuft (Race bei Close → sofort Reconnect), oder ein anderes
lokales Programm. Abhilfe: Connect bei Errno 16 kurz wiederholen (z. B. 8 × 0,5 s).
---

## 4. Leakthrough-Pegel (Ambient)

| Aktion | Frame |
|---|---|
| Pegel setzen (N = 0x00..0x10) | `OUT ff 03 00 01 00 1d cc 24 <N>` |
| Quittung | `IN  ff 03 00 00 00 1d cd 24` (leer) |
| Pegel lesen | `OUT ff 03 00 00 00 1d cc 25` |
| Antwort | `IN  ff 03 00 01 00 1d cd 25 <N>` |
| Notification bei Knopfdruck | `IN  ff 03 00 01 00 1d cd 25 <N>` (unaufgefordert) |

- **`cc24` = SET Leakthrough-Pegel, `cc25` = GET.**
- Wertebereich **0..16 (0x00..0x10)**. `0x00` = aus, `0x10` = Maximum.
  Werte > 0x10 werden vom Gerät auf 0x10 gekappt.
- Monoton lauter mit steigendem Wert. Hörbar deutlich mehr als die offiziellen +5 dB.
- Der **Hardware-Knopf** (Button Control Scheme 3, links 3×) setzt den Mittelwert `0x08`.
- **NICHT persistent:** Nach Aus-/Einschalten bzw. Case fällt der Pegel auf `0x08`
  zurück. Deshalb muss die App den Wunschpegel nach jedem Verbinden neu setzen.
---

## 5. Vollständige Parameter-Tabelle (aus Mitschnitten)

Vertrauensgrad: ✓ gesichert, ~ plausibel, ? unbekannt.

| ID (GET) | SET | Wert (Beispiel) | Bedeutung | Konf. |
|---|---|---|---|---|
| cc25 | cc24 | 00..10 | **Leakthrough-Pegel** | ✓ |
| cc0d | cc0c | 01..16 | Lautstärke (wahrsch. Media) | ~ |
| cc0a | cc0a SET / cc0b GET: **L/R-Balance** = `<Seite:00=L,01=R> <dB:00-0c>`, Mitte=dB 0 | 2 Byte |
| cc0f / cc11 | GET der Ton-Lautstärke (SET cc0e) / Anruf-Lautstärke (SET cc10), persistent | ✓ |
| cc05 | — | 2 Bytes, z. B. 61 64 | Akku L/R in % (0x61=97, 0x64=100) | ✓ |
| cc15 | — | 03 | Button Control Scheme | ✓ |
| cc21 | — | "FIIO UTWS5" (ff0a-Präfix) | Gerätename | ✓ |
| cc19 | (cc18?) | braucht Arg `<preset><band>` | EQ-Band: Freq/Gain/Q | ✓ |
| cc2f | cc30 | braucht Arg `<index>` → "UserEq1".. | EQ-Preset-Name (GET cc2f, SET cc30, Abschnitt 13) | ✓ |
| cc02 | cc01 | 00–03 | DAC-Tiefpassfilter (Abschnitt 13) | ✓ |
| cc17 | cc16 | 00/01 | EQ on/off | ✓ |
| cc13 | cc12 | 18 | Idle-Poweroff in Minuten (00 = aus) | ✓ |
| cc1b | cc1a | 08 | aktives EQ-Preset (0–9, Abschnitt 11) | ✓ |
| cc1d | cc1c | 01 | Prompt-Sprache (01 EN, 02 CN) | ✓ |
| cc1f | cc1e | 01 | Indicator Lights | ✓ |
| cc23 | — | 00 | ? | ? |
| cc27 | — | 00 | ? | ? |
| cc2a | — | 0a | **aktuell aktiver A2DP-Codec** (nur lesen; auch als unsolicited `cd2a`), s. Abschnitt 12 | ✓ |
| cc2e | — | 4f | Bitmaske der **unterstützten** Zusatz-Codecs (4f = alle fünf) | ✓ |
| cc29 | cc28 | 0401 | Bitmaske der **aktivierten** Zusatz-Codecs + 1 unbekanntes Byte, s. Abschnitt 12 | ✓ |
| cc7f | — | 5328e2 | ? | ? |

### EQ-Band-Format (cc19)
Request: `cc19` + `<preset_id> <band_index>` (je 1 Byte), z. B. `0100`.
Response-Payload (9 Byte), Beispiel `01 00 00 5a 00 2d 00 19 00`:
`<preset> <band> <freq:2> <gain:2> <q:2> <?>`. 10 Bänder (band 00..09),
drei User-Presets (UserEq1/2/3).

### EQ / PEQ — SET-Befehle (aus Mitschnitt mit bekannten Werten)

**`cc18` = PEQ-Band setzen.** Format (9 Byte Payload):
```
cc18 <preset:1> <band:1> <gain:int16 BE> <freq:uint16 BE> <q:uint16 BE> <filter:1>
```
- gain: signed, 0,1-dB-Schritte, Bereich ±120 (= ±12,0 dB). +12dB=0x0078, -12dB=0xff88.
- freq: Hz direkt (z. B. 50 = 0x0032).
- Q: Wert ×100 (0,25=0x0019, 0,50=0x0032, 1,41=0x008d).
- filter: 0x00=Peak/Bell, 0x01=LowShelf, 0x02=HighShelf.
- band: 0..9 (10 Bänder). preset: 1 (UserEq-Slot).
- Lesen weiterhin per `cc19` (GET, arg `<preset><band>`), Format identisch.

Beispiel Band 0 → +12 dB / 50 Hz / Q 0,5 / Peak:
`ff 03 00 09 00 1d cc 18 01 00 00 78 00 32 00 32 00`

Weitere SET-Befehle, aus Mitschnitten zugeordnet:

| ID (SET) | Bedeutung | Werte / Format |
|---|---|---|
| cc18 | PEQ-Band ✓ am Gerät bestätigt | s. o. |
| cc16 | EQ on/off | 01 / 00 |
| cc1e | Indicator Lights on/off | 01 / 00 |
| cc0c | Earbud Volume | 1 Byte (0b, 0f …) |
| cc0e | Tone Volume (Ansagen) | 1 Byte (13 …) |
| cc10 | Call Volume | 1 Byte (14 …) |
| cc2b | EQ Master Gain ✓ am Gerät bestätigt (GET: cc2c mit Arg `<preset>`) | `<preset> <int16 0,1dB>`, z. B. 01 ff88 = -12 dB |
| cc12 | idle-poweroff in Minuten ✓ bestätigt (GET: cc13). 0x00 = OFF, 0x1e = 30 Min, 0x0f = 15 Min | 1 Byte, 0x00..0x1e |
| cc09 | ⚠️ DESTRUKTIV: droppt Verbindung, erzwingt Reconnect — Shutdown oder Clear Pairing (aus Log nicht eindeutig trennbar) | 1 Byte (03) |

Erinnerung an die bisherigen SETs: cc24 (Leakthrough-Pegel), cc0c (Earbud-Vol),
cc16 (EQ on/off). Die GET-Gegenstücke sind meist die ID+1 (cc18 SET ↔ cc19 GET).

### ⚠️ Destruktive Befehle
| Befehl | Payload | Funktion | Verhalten im Mitschnitt |
|---|---|---|---|
| `cc09` | `03` | **Shutdown** | Antwort `cd09` (leer), ~2 s später Disconnect, Gerät aus. |
| `cc07` | – (leer) | **Reset Pairing** | Antwort `cd07` (leer), ~6 s später bricht die Verbindung ab; danach muss neu gekoppelt werden. |

Beide nur nach ausdrücklicher Rückfrage senden, nie automatisch. `cc07` löscht die gesamte
Pairing-Liste: Alle Hosts müssen danach neu koppeln.

### Button Scheme
`cc15` = Button Control Scheme. Nur mit 03 funktioniert der Hardware-Knopf für den Ambient-Mode
(links 3×). Die Apps dieses Projekts lesen den Wert nur und schreiben ihn nie.

### ⚠️ Warnung: nicht blind enumerieren
Ungerade IDs sind nicht durchgehend Lesebefehle: `cc07`, `cc09` und `cc01` lösen Aktionen aus.
Nur die bekannten IDs ansprechen, keinen Vollscan.

---

## 9. Referenz: Roh-Frames aus dem Mitschnitt

```
OUT ff010000000a0005                  init (get api version)
IN  ff030001000a800501                init ack
OUT ff030000001dcc21                  get device name
IN  ff03000a001dcd21 ff0a4649494f20555457   "..FIIO UTW"
IN  ff030003001dcd21 5335ff                 "S5."
OUT ff030001001dcc24 10                set leakthrough = 16
IN  ff030000001dcd24                  ack (leer)
OUT ff030000001dcc25                  get leakthrough
IN  ff030001001dcd25 10                     = 16
IN  ff030001001dcd25 08                unsolicited (Knopf → 8)
IN  ff030001001dcd25 00                unsolicited (Knopf → aus)
```

---

## 11. EQ komplett: Preset-Auswahl & Slot-Konvention (bestätigt am Gerät)

**Aktives Preset wählen:** `cc1a` SET / `cc1b` GET, 1 Byte, Wert 0..9:

| 0 Jazz | 1 Pop | 2 Rock | 3 Dance | 4 R&B | 5 Klassik | 6 Hip-Hop | 7 UserEq1 | 8 UserEq2 | 9 UserEq3 |

Built-in-Presets (0..6) werden nur per `cc1a` gewählt; ihre Bänder sind fest.
Editierbar sind nur die drei User-Slots.

**User-Slot-Byte (anderer Index als cc1a!)** für `cc18` (SET band), `cc19`
(GET band) und `cc2f` (GET name):

- `00` = UserEq1
- `01` = UserEq2
- `02` = UserEq3

Also: `cc18 <slot:0-2> <band:0-9> <gain:int16 0.1dB> <freq:u16 Hz> <q:u16 ×100> <filter>`.
`cc2b`/`cc2c` (Master-Gain) nutzen dasselbe Slot-Byte.
`cc2f <0-2>` → `<index><ASCII-Name\0>` (z. B. „UserEq2").

**Konsequenz:** Das Gerät ist die gemeinsame Quelle der Wahrheit für die Slots.

### Weitere neu gemappte Befehle
- `cc16` = EQ on/off (bestätigt).
- `cc1c` SET / `cc1d` GET = Prompt-Sprache: `01`=Englisch, `02`=Chinesisch.
- `cc0a` SET / `cc0b` GET = **L/R-Balance**: `<Seite:00=L,01=R> <dB:0-12>`. Mitte = dB 0. Anhebung einer Seite, keine Dämpfung.
- `cc09 03` = Shutdown, `cc07` = Reset Pairing (s. „Destruktive Befehle", Abschnitt 5).

---

## 12. Codec-Auswahl

| Befehl | Richtung | Payload | Bedeutung |
|---|---|---|---|
| `cc28` | SET | `<maske:1 Byte>` | aktivierte Zusatz-Codecs setzen. Antwort `cd28` (leer), **~0,5 s später startet der Hörer neu** (Disconnect 0x13, Reconnect nach 11–15 s). |
| `cc29` | GET | `<maske> <byte2>` | aktivierte Zusatz-Codecs lesen |
| `cc2e` | GET | `<maske>` | vom Gerät unterstützte Zusatz-Codecs (`4f`) |
| `cc2a` | GET / Notification | `<codec>` | gerade ausgehandelter A2DP-Codec |

**Bitmaske (cc28 / cc29 / cc2e):** SBC ist immer an und hat kein Bit.

| Bit | Wert | Codec |
|---|---|---|
| 0 | `01` | aptX Adaptive |
| 1 | `02` | AAC |
| 2 | `04` | LDAC |
| 3 | `08` | aptX |
| 6 | `40` | LHDC |

Belegt durch die Schreibfolge `00` (alle aus) → `40` → `08` → `04` → `02` → `01` → `4f`
(alle), jeweils nach dem Reconnect per `cc29` zurückgelesen. Bits 4, 5, 7 sind
unbenutzt; nicht setzen.

**Aktiver Codec (cc2a):** `00` = noch kein A2DP-Stream konfiguriert, `01` = SBC,
`03` = AAC, `05` = aptX, `0a` = LDAC. Werte für aptX Adaptive und LHDC sind unbekannt:
das Testtelefon hat bei „nur aptX Adaptive" und „nur LHDC" jeweils SBC (`01`) ausgehandelt.
Direkt nach dem Connect kommt oft erst `00`, kurz danach unsolicited `cd2a <codec>`.

**Offen:** Die Bedeutung des zweiten Bytes von `cc29` ist unbekannt.

**Für die App:** Checkboxen aus `cc2e` (unterstützt) und `cc29` (aktiv) aufbauen,
Schreiben per `cc28` nur nach Rückfrage („Hörer startet neu"), danach Reconnect +
Ready-Check abwarten und `cc29` zurücklesen. Aktiven Codec aus `cc2a` anzeigen und
`cd2a`-Notifications mitlesen.

---

## 13. Preset-Rename und DAC-Filter

### User-Preset umbenennen
| Befehl | Richtung | Payload | Bedeutung |
|---|---|---|---|
| `cc30` | SET | `<slot:0-2><ASCII-Name>` | Name setzen, Antwort `cd30` (leer). Kein Neustart. |
| `cc2f` | GET | `<slot:0-2>` → `<slot><Name>` | Name lesen |

Beispiel: `cc30 02 48 65 78 61 20 43 72 69` setzt Slot 2 auf „Hexa Cri“.

- **Namensfeld = 8 Byte, Grenze liegt in der Firmware** (am Gerät getestet):
  Ein 9-Zeichen-Name („Hexa Crix") wird mit `cd30` quittiert, gespeichert bleiben nur
  8 Zeichen; die Nachbar-Slots bleiben unberührt. Die Original-App lässt ebenfalls nur 8 zu.
- **C-String-Semantik:** Der Name endet am ersten `00`, der Rest des Felds wird mit `00`
  gefüllt. Test: `cc30 02 41 00 42 ff 80 01 7f 43` → Readback `02 41 00 00 00 00 00 00 00`.
  Kürzere Namen sind damit unproblematisch (mit oder ohne Auffüllen). Beim Lesen bis
  zum ersten `00` oder Payload-Ende parsen. Ein 8-Zeichen-Name kommt ohne Terminator.
- **Alle Bytes außer `00` werden unverändert gespeichert** (am Gerät getestet):
  `cc30 02 41 ff 80 01 7f 0a e9 42` → Readback identisch. Das Feld fasst also 8 Byte
  mit je 255 Werten; damit lassen sich längere Namen gepackt ablegen (siehe Abschnitt 14). Klartext-Namen ≤ 8 Zeichen bleiben ASCII.
- Achtung Paarung: hier ist GET = `cc2f` (ungerade), SET = `cc30` (gerade, GET+1).

Die Namen liegen damit im Hörer; alle Clients lesen sie per `cc2f`, kein Sync nötig.

### DAC-Tiefpassfilter (AK4332)
| Befehl | Richtung | Payload |
|---|---|---|
| `cc01` | SET | `<filter:0-3>`, Antwort `cd01` (leer). Kein Neustart. |
| `cc02` | GET | → `<filter>` |

| Wert | Filter |
|---|---|
| `00` | Sharp Roll-Off |
| `01` | Slow Roll-Off |
| `02` | Short Delay Sharp Roll-Off |
| `03` | Short Delay Slow Roll-Off |

Belegt durch die Schreibfolge 00 → 01 → 02 → 03 in genau dieser Reihenfolge, die ersten
drei per `cc02` zurückgelesen. Wert vor dem Test: `01` (Slow Roll-Off). Achtung Paarung:
auch hier SET ungerade (`cc01`), GET gerade (`cc02`). `cc01` nie ohne Payload senden.

### Paarungsregel (Zusammenfassung)
Meist SET = gerade, GET = SET+1. Ausnahmen: `cc01`/`cc02` (SET/GET), `cc2f`/`cc30`
(GET/SET), `cc2b`/`cc2c` (SET/GET), sowie die Aktionen `cc07` und `cc09`. Clients
sollten eine feste Tabelle nutzen, keine Regel.

---

## 14. Lange Preset-Namen „NameExt2": UserEq3 als Namensspeicher (eigene Konvention)

**Ziel:** vollständige AutoEQ-Namen inkl. Rig („Truthear Hexa - 711 in-ear") im Hörer
ablegen, ohne Sync zwischen den Clients. UserEq3 (Slot 2) wird nie aktiviert und dient
als Speicher für UserEq1 und UserEq2.

**Am Gerät bestätigt:** UserEq3 bleibt beim Lesen und Schreiben inaktiv. Clients lesen den Zustand
nach jedem Verbinden neu und prüfen Schreibvorgänge durch Zurücklesen.

### Dateien (Vertrag für alle Clients)
- `nameext2_dict.json` (in beiden Apps enthalten): **eingefrorenes** Wörterbuch, JSON-Array mit 11 077 Strings,
  Reihenfolge = Index. Nie ändern; eine neue Liste bräuchte eine neue Kennung („NameExt3").
- Testvektoren: `desktop/tests/data/nameext2_testvectors.json`.
Bindend sind Wörterbuch, Decoder und Layout. Encoder dürfen sich unterscheiden, solange
der Decoder den Text exakt wiederherstellt.

### Text-Codec (Bytestrom ohne `00`)
| Byte | Bedeutung |
|---|---|
| `20`–`7E` | ASCII-Zeichen direkt |
| `01`–`04`, dann n Byte | ein rohes UTF-8-Zeichen mit n Byte |
| `80`–`EF` | Wörterbuch-Eintrag `D[b − 0x80]` (0–111) |
| Präfix P, dann x (`01`–`FF`) | Eintrag `D[112 + p·255 + (x − 1)]`; P = `F0`–`FF` → p = P − 0xF0 (0–15); P = `05`–`1F` → p = 16 + P − 0x05 (16–42) |
| `00`, `7F` | kommen im Strom nicht vor |

Encoder (Referenz): kürzeste Zerlegung per dynamischer Programmierung von hinten; an
jeder Position entweder ein Zeichen als Literal oder ein Wörterbuch-Eintrag beliebiger
Länge (auch 1 Zeichen, z. B. Umlaute). Passt der Strom nicht in 26 Byte: letztes Zeichen
entfernen, abschließende Leerzeichen/Bindestriche entfernen, erneut versuchen.

### Layout im Hörer
- **Kennung:** Name von Slot 2 = `NameExt2`. Nur dann gilt das Schema.
- **Kurzer Name** (≤ 8 Byte UTF-8, erstes Byte ≠ `7F`): Klartext im eigenen Namensfeld
  (`cc30`), wie bisher. Die Original-App zeigt ihn normal.
- **Langer Name:** Strom (max 26 Byte).
  - Namensfeld des Slots = `7F` + Strom[0:7], mit `00` aufgefüllt.
  - Ist der Strom ≥ 7 Byte (Namensfeld voll), kommen Strom[7:26] in 5 Bänder von Slot 2:
    Slot 0 → Bänder 0–4, Slot 1 → Bänder 5–9. Ist er kürzer, werden die Bänder weder
    geschrieben noch gelesen.
- **Bänder:** die 19 Byte (mit `00` aufgefüllt) als eine 152-Bit-Zahl X (big-endian),
  zerlegt in 5 Stücke zu 31 Bit, höchstwertiges Stück ins erste Band:

```
c_i    = (X >> (31 * (4 - i))) & 0x7FFFFFFF      # i = 0..4
freq   = 20 + (c >> 17)                          # 14 Bit → 20 … 16403 Hz
q*100  = 25 + ((c >> 8) & 0x1FF)                 #  9 Bit → Q 0,25 … 5,36
r      = c & 0xFF
filter = r // 121                                # 0 Peak, 1 LowShelf, 2 HighShelf
gain   = -(r % 121)                              # 0 … −12,0 dB in 0,1 dB, nie positiv
```
  Schreiben `cc18 <02><band><gain:int16><freq:u16><q:u16><filter>`, lesen `cc19 <02><band>`.
  Alle Werte sind gültige EQ-Werte ohne Anhebung: Wird UserEq3 doch einmal aktiviert,
  klingt es schief, aber nie lauter.

### Lesen
1. Name von Slot 2 ≠ `NameExt2` → Schema inaktiv, Namensfelder sind Klartext.
2. Namensfeld des Slots lesen (bis zum ersten `00`). Erstes Byte ≠ `7F` → Klartext.
3. Sonst Strom = Namensfeld ab Byte 1. Ist das Namensfeld 8 Byte lang: 5 Bänder lesen,
   zurückrechnen (Bereiche prüfen: freq 20–16403, q 25–536, filter 0–2, gain −120–0,
   r ≤ 255, X < 2^152), Bytes bis zum ersten `00` anhängen.
4. Strom decodieren. Bei Bereichs- oder Decodierfehler: Namen als „unlesbar" behandeln
   und das Namensfeld roh anzeigen.
Benennt jemand den Slot in der Original-App um, steht dort wieder Klartext ohne `7F`, und die
alten Bandwerte werden ignoriert.

### Schreiben
1. Kurz → `cc30` mit Klartext. Lang → Strom bilden (ggf. kürzen), `cc30` mit `7F`-Kopf,
   bei Strom ≥ 7 Byte die 5 Bänder schreiben (~150 ms Pause je Band).
2. Zurücklesen und mit dem gespeicherten Text vergleichen.

### Einrichten (einmalig, mit Rückfrage)
Aktives Preset darf nicht 9 sein. Alle 10 Bänder von Slot 2 auf `gain 0, 20 Hz, Q 0,25,
Peak`, dann Slot 2 in `NameExt2` umbenennen. Steht dort noch `NameExt1`, vorher die alten
Langnamen lesen und danach im neuen Format schreiben. NameExt1 zum Lesen: Kopf = 8 Byte Klartext, 5 Bänder mit gain 0 und je 24 Bit
`v = ((freq−20)<<10) | ((q−25)<<1) | filter`, die 15 Byte = `crc8(Kopf)` + 14 Byte Rest
(crc8: Polynom 0x07, Start 0).

### Regeln für die Apps
- UserEq3 nie aktivieren (`cc1a 09` nicht senden), nicht als Preset anbieten, nicht
  umbenennen, seine Bänder nicht im EQ-Editor zeigen. Preset-Liste: 7 feste + UserEq1/2.
- Beim Import aus AutoEQ den Namen als „<Modell> - <Rig>" bilden (Rig = zweiter Pfadteil
  in der AutoEQ-Struktur, z. B. `711 in-ear`); so ist er im Wörterbuch am kürzesten.
- Bei eigenen Namen die Länge live prüfen (Strom ≤ 26 Byte) und anzeigen, was gespeichert
  wird, falls gekürzt werden muss.
- Ohne eingerichtetes Schema wie bisher verhalten (8 Byte, drei Slots) und das Einrichten
  anbieten.

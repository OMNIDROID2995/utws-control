"""Schematische Impulsantworten der vier AK4332-Tiefpassfilter (8-fach überabgetastet, x in Abtastperioden 1/fs)."""
import json, numpy as np
OS = 8            # Punkte pro Abtastperiode
SPAN = 70         # dargestellte Abtastperioden

def lowpass(center_periods, beta):
    n = int(round(center_periods * OS)) * 2 + 1
    k = np.arange(n) - (n - 1) / 2
    h = np.sinc(k / OS) * np.kaiser(n, beta)       # Grenzfrequenz fs/2
    return h / h.sum()

def min_phase(h, nfft=1 << 15):
    mag = np.maximum(np.abs(np.fft.fft(h, nfft)), 1e-7)
    cep = np.fft.ifft(np.log(mag)).real
    w = np.zeros(nfft); w[0] = 1; w[1:nfft // 2] = 2; w[nfft // 2] = 1
    return np.fft.ifft(np.exp(np.fft.fft(cep * w))).real[:len(h)]

def place(h, start_periods):
    out = np.zeros(SPAN * OS + 1)
    s = int(round(start_periods * OS))
    m = min(len(h), len(out) - s)
    out[s:s + m] = h[:m]
    return out / np.max(np.abs(out))

sharp = lowpass(30.0, 7.5)
slow = lowpass(6.5, 9.0)
curves = [
    place(sharp, 33.5 - 30.0),          # Sharp Roll-Off: symmetrisch, lange Vor- und Nachschwinger
    place(slow, 8.2 - 6.5),             # Slow Roll-Off: symmetrisch, kurz
    place(min_phase(sharp), 2.1),       # Short Delay Sharp: keine Vorschwinger, lange Nachschwinger
    place(min_phase(slow), 0.25),        # Short Delay Slow: keine Vorschwinger, kurz
]
for c in curves:
    print("peak at %.2f periods, min %.3f, energy before peak %.4f" % (np.argmax(c) / OS, c.min(), np.sum(c[:np.argmax(c) - OS] ** 2) / np.sum(c ** 2)))
json.dump({"points_per_sample": OS, "span": SPAN, "curves": [[round(float(v), 4) for v in c] for c in curves]}, open("dac_filters.json", "w"))

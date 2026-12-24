# Manual QA checklist — Taichung route

A ~30 minute ride covering every alert path. Best route: a loop in the
西屯/南屯 area — 臺灣大道, 五權西路, and 環中路 have a high camera density
(176 cameras in Taichung; check the map screen for your exact loop).

## Before riding

- [ ] Fresh install: onboarding shows location → background location →
      notifications → battery optimisation, in that order, each card
      disappearing once granted.
- [ ] Settings → database shows today's-ish data version and ~3100 cameras.
- [ ] "Check for update now" on Wi-Fi answers "Already up to date" (or
      updates).
- [ ] Language override to Français recreates the UI in French; TTS test
      alert speaks French (use mock location, see mock-location.md).
- [ ] Bluetooth: pair the helmet/headset, play music from another app.

## On the ride (phone mounted, screen on)

- [ ] Speed readout tracks the speedometer (GPS reads a few km/h lower —
      expected).
- [ ] Approaching a known fixed camera at steady speed: chime + one alert
      at roughly `lead-time × speed` before the camera; distance and limit
      in the utterance match the camera.
- [ ] Music ducks during the alert and resumes after — it must not stop.
- [ ] Passing the same camera again (loop back): it alerts again (re-armed).
- [ ] A camera on the opposite carriageway (one you can identify on the map
      with a bearing) does NOT alert.
- [ ] Ride a stretch with no cameras: silence, no phantom alerts.
- [ ] Screen off for 5+ minutes while riding: alerts still fire (this is
      the battery-optimisation test — the single most common failure).
- [ ] Google Maps navigating in front, TW SpeedTrap in background: both
      audio streams work; alert speaks over/after Maps guidance.
- [ ] Notification shows live speed and nearest-camera distance; Stop
      button in the notification stops detection.

## After

- [ ] Battery drain for the ride is acceptable (~5–8%/h screen-off is
      normal for 1 Hz GPS).
- [ ] `adb logcat -s DetectionService` (or a logcat app) shows one alert
      per approach, none doubled.
- [ ] Stop detection: notification disappears, GPS indicator goes away.

## New in v1.6.0 — only a phone can tell

The engine changes were replayed on real roads and the voice queue rules are
unit-tested, but none of this has run on a device yet.

- [ ] Two cameras close together (臺灣大道 / 惠來路 area, or any junction with a
      speed and a red-light camera): both are announced, nearest first, the
      second one without a chime and without cutting the first.
- [ ] On a phone whose default voice is not Google's (Samsung): Settings →
      Voice shows no warning and alerts speak with that voice.
- [ ] Update or force-stop the voice app during a ride: the next alert plays
      at least the chime, and speech is back within a minute.
- [ ] With every voice engine disabled (Android settings → Apps): one chime per
      camera, and none in the minutes after it.
- [ ] A tunnel longer than a minute: amber bubble and "GPS signal lost" in the
      notification after 8 s, one spoken notice after a minute, "GPS signal
      back" at the exit. Parked indoors: no spoken notice.
- [ ] A hairpin or tight bend with a camera behind it (台7乙 9.1K, 臺20 46.95K):
      announced again on the leg that reaches the camera.
- [ ] 北宜 26K westbound or 台2 瑞芳: "end of zone, average …" is heard, and no
      "average too high" at the limit.
- [ ] Tap just beside the round bubble: nothing happens. Dock it at the right
      edge, let an alert pass: it is back at the edge.
- [ ] Double-tap ← in Settings: the main screen, not a blank one.
- [ ] Intercom reconnects during a ride: no "tap to start" notification.
- [ ] Android 17 only: a ride auto-started by Bluetooth with the bubble off
      speaks and ducks the music (`adb logcat | grep AudioHardening` is empty).

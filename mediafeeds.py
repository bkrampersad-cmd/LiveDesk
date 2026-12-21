"""
mediafeeds.py - Live data for Lively's audio and now-playing web APIs:

    livelyAudioListener(array)   128 spectrum values of whatever Windows is
                                 playing (WASAPI loopback via `soundcard`),
                                 ~30 times a second. Used by audio-reactive
                                 wallpapers (Living Room, Music TV, Fluids).
    livelyCurrentTrack(json)     the song in Windows' media controls (Spotify,
                                 browser, Media Player...): title, artist,
                                 album art. Via the WinRT media-session API
                                 (`winrt-Windows.Media.Control`). Used by
                                 Music Tunnel, Living Room, Music TV.

Both feeds only run while a visible web wallpaper actually defines the
matching function, and both are optional: if the library is missing or the
device refuses, the wallpaper simply gets no data (logged, never fatal).
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import threading
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger("mediafeeds")
BINS = 128


class AudioFeed(QObject):
    """System audio spectrum, shaped like Lively's (128 smoothed FFT
    magnitudes, unnormalised so loud music gives values of a few units)."""
    spectrum = Signal(str)                 # JSON array text

    _inst: Optional["AudioFeed"] = None

    @classmethod
    def instance(cls) -> "AudioFeed":
        if cls._inst is None:
            cls._inst = AudioFeed()
        return cls._inst

    def __init__(self):
        super().__init__()
        self.subscribers = 0
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.failed = False

    def subscribe(self):
        self.subscribers += 1
        # Start a capture thread unless one is running and still wanted. A thread
        # that was just told to stop may still be alive for a moment, so each
        # thread gets its own stop event and a fresh one is started here.
        running = self._thread is not None and self._thread.is_alive() and not self._stop.is_set()
        if not self.failed and not running:
            self._stop = threading.Event()
            self._thread = threading.Thread(target=self._run, args=(self._stop,), name="AudioFeed", daemon=True)
            self._thread.start()

    def unsubscribe(self):
        self.subscribers = max(0, self.subscribers - 1)
        if not self.subscribers:
            self._stop.set()

    def _run(self, stop: threading.Event):
        try:
            import numpy as np
            import soundcard as sc
        except Exception as e:                                       # noqa: BLE001
            log.warning("Audio visualizer unavailable (%s)", e)
            self.failed = True
            return
        rate, block = 48000, 1024
        window = np.hanning(block)
        prev = [np.zeros(BINS), np.zeros(BINS)]
        while not stop.is_set():
            try:
                speaker = sc.default_speaker()
                mic = sc.get_microphone(id=str(speaker.name), include_loopback=True)
                with mic.recorder(samplerate=rate, blocksize=block) as rec:
                    log.info("Audio visualizer listening to %s", speaker.name)
                    current = speaker.name
                    n = 0
                    while not stop.is_set():
                        data = rec.record(numframes=block)            # ~21 ms at 48 kHz
                        mono = data.mean(axis=1) if data.ndim > 1 else data
                        if len(mono) < block:
                            continue
                        mag = np.abs(np.fft.rfft(mono[:block] * window))[:BINS] / np.sqrt(block) * 2.0
                        prev = [prev[1], mag]
                        v = (prev[0] + prev[1]) / 2                     # vertical smoothing
                        v = np.convolve(v, np.ones(3) / 3, mode="same")  # horizontal smoothing
                        n += 1
                        if n % 2 == 0:                                  # ~23 updates per second
                            self.spectrum.emit(json.dumps([round(float(x), 4) for x in v]))
                        if n % 200 == 0 and sc.default_speaker().name != current:
                            break                                       # output device changed
            except Exception as e:                                   # noqa: BLE001
                log.warning("Audio capture stopped: %s", e)
                stop.wait(3)


class TrackFeed(QObject):
    """Now-playing info from Windows' media session, polled every 2 s on a
    worker thread; emits only when something changes."""
    track = Signal(str)                    # JSON text (or "null")

    _inst: Optional["TrackFeed"] = None

    @classmethod
    def instance(cls) -> "TrackFeed":
        if cls._inst is None:
            cls._inst = TrackFeed()
        return cls._inst

    def __init__(self):
        super().__init__()
        self.subscribers = 0
        self.last = "null"
        self._key = None
        self._busy = False
        self.failed = False
        self.timer = QTimer(self, interval=2000)
        self.timer.timeout.connect(self._poll)

    def subscribe(self):
        self.subscribers += 1
        if not self.failed and not self.timer.isActive():
            self.timer.start()
            self._poll()

    def unsubscribe(self):
        self.subscribers = max(0, self.subscribers - 1)
        if not self.subscribers:
            self.timer.stop()

    def _poll(self):
        if self._busy or self.failed:
            return
        self._busy = True
        threading.Thread(target=self._work, name="TrackFeed", daemon=True).start()

    def _work(self):
        try:
            info = asyncio.run(self._read())
            text = json.dumps(info)
            if text != self.last:
                self.last = text
                self.track.emit(text)
        except ImportError as e:
            log.warning("Now-playing info unavailable (%s)", e)
            self.failed = True
            QTimer.singleShot(0, self.timer.stop)
        except Exception as e:                                       # noqa: BLE001
            log.debug("now playing: %s", e)
        finally:
            self._busy = False

    async def _read(self):
        from winrt.windows.media.control import \
            GlobalSystemMediaTransportControlsSessionManager as Manager
        mgr = await Manager.request_async()
        session = mgr.get_current_session()
        if session is None:
            self._key = None
            return None
        p = await session.try_get_media_properties_async()
        key = (p.title, p.artist, p.album_title)
        thumb = self._thumb_cache if key == self._key else await self._thumbnail(p)
        self._key, self._thumb_cache = key, thumb
        try:
            ptype = str(p.playback_type.value) if p.playback_type is not None else None
        except Exception:                                            # noqa: BLE001
            ptype = None
        return {"AlbumArtist": p.album_artist, "AlbumTitle": p.album_title,
                "AlbumTrackCount": p.album_track_count, "Artist": p.artist,
                "Genres": list(p.genres or []), "PlaybackType": ptype, "Subtitle": p.subtitle,
                "Thumbnail": thumb, "Title": p.title, "TrackNumber": p.track_number}

    _thumb_cache = None

    @staticmethod
    async def _thumbnail(p) -> Optional[str]:
        if p.thumbnail is None:
            return None
        try:
            from winrt.windows.storage.streams import Buffer, InputStreamOptions
            stream = await p.thumbnail.open_read_async()
            size = int(stream.size)
            if not size or size > 8_000_000:
                return None
            buf = Buffer(size)
            await stream.read_async(buf, size, InputStreamOptions.READ_AHEAD)
            return base64.b64encode(bytes(memoryview(buf))[:buf.length]).decode()
        except Exception as e:                                       # noqa: BLE001
            log.debug("thumbnail: %s", e)
            return None

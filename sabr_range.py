# Download only a clip of a video whose DASH streams are served through SABR.
#
# YouTube now serves the adaptive (DASH) streams of many videos only through
# SABR, a protocol in which the client sends its playback position and the
# server answers with the media segments around it, so ffmpeg can't seek in
# them. pytubefix implements SABR but always plays the whole video; here we
# start at the requested position and stop at the end of the clip.
#
# The server sometimes gives up, so the clip is downloaded in blocks that are
# retried with a new session, and then joined with ffmpeg. Video is not
# re-encoded; audio is decoded and encoded once so there are no gaps.
#
# This uses pytubefix internals (pytubefix.sabr), tested with pytubefix 11.4.

from pytubefix.sabr.core.server_abr_stream import ServerAbrStream, SABRError

BLOCK_SECONDS = 60
# The first segment requested is sometimes skipped, so start a bit earlier
LEAD_SECONDS = 10
MAX_ATTEMPTS = 8
# MWEB is the client that gets a valid PoToken most reliably
CLIENTS = ('MWEB', 'MWEB', 'WEB')


class ClipServerAbrStream(ServerAbrStream):

    def __init__(self, *args, start_ms, end_ms, open_file, **kwargs):
        super().__init__(*args, **kwargs)
        self.start_ms = start_ms
        self.end_ms = min(end_ms, self.totalDurationMs)
        self.open_file = open_file
        self.writers = {}

    def emit(self, data):
        # Asking for a video stream makes the server send its audio too
        for fmt in data['initialized_formats']:
            itag = fmt['formatId']['itag']
            if itag not in self.writers:
                self.writers[itag] = self.open_file(itag, fmt.get('mimeType') or '')
            for chunk in fmt['mediaChunks']:
                self.writers[itag](chunk)

    def start(self):
        stream = self.stream
        resolution = int(stream.resolution.replace('p', ''))
        video_format = [{'itag': stream.itag,
                         'lastModified': int(stream.last_Modified),
                         'xtags': stream.xtags}]
        client_abr_state = {
            'lastManualDirection': 0,
            'timeSinceLastManualFormatSelectionMs': 0,
            'lastManualSelectedResolution': resolution,
            'stickyResolution': resolution,
            'playerTimeMs': self.start_ms,
            'visibility': 0,
            'drcEnabled': stream.is_drc,
            'enabledTrackTypesBitfield': 0  # audio and video
        }
        while client_abr_state['playerTimeMs'] < self.end_ms:
            data = self.fetch_media(client_abr_state, [], video_format)
            if data.get('sabr_error'):
                self.reload()
            self.emit(data)
            if data.get('sabr_context_update'):
                if self.maximum_reload_attempt > 0:
                    continue
                raise SABRError('SABR failed to update context')

            main_format = next((fmt for fmt in data.get('initialized_formats', [])
                                if 'video' in (fmt.get('mimeType') or '')), None)
            for fmt in data.get('initialized_formats', []):
                self.previous_sequences[fmt['formatKey']] = [
                    seq.get('sequenceNumber', 0) for seq in fmt.get('sequenceList', [])]

            if not self.RELOAD and (main_format is None or not main_format.get('sequenceList')):
                self.reload()
            if self.RELOAD:
                if self.maximum_reload_attempt > 0:
                    self.RELOAD = False
                    continue
                raise SABRError('SABR maximum reload attempts reached')
            if main_format['sequenceCount'] == main_format['sequenceList'][-1].get('sequenceNumber'):
                break

            # Continue from the end of the last segment received
            last = main_format['sequenceList'][-1]
            if last.get('startMs') is not None:
                player_time = int(last['startMs']) + int(last.get('durationMs') or 0)
            else:
                player_time = client_abr_state['playerTimeMs'] + sum(
                    seq.get('durationMs', 0) for seq in main_format['sequenceList'])
            client_abr_state['playerTimeMs'] = max(player_time, client_abr_state['playerTimeMs'] + 1000)


def get_highest_resolution_video(yt, url=None):
    # Prefer H.264 (avc1) among streams of the same resolution and fps
    from pytubefix import YouTube
    candidates = [yt]
    if url is not None:
        try:
            candidates.insert(0, YouTube(url, client='MWEB'))
        except Exception:
            pass
    for candidate in candidates:
        streams = [s for s in candidate.streams.filter(only_video=True, file_extension='mp4')
                   if s.is_sabr and s.resolution]
        if streams:
            return max(streams, key=lambda s: (int(s.resolution[:-1]), getattr(s, 'fps', 0) or 0,
                                               (s.video_codec or '').startswith('avc1')))
    return None


def download_block(url, itag, start, end, folder, name):
    from pytubefix import YouTube
    import os
    error = None
    for attempt in range(MAX_ATTEMPTS):
        paths = {}
        files = []

        def open_file(itag, mime_type):
            kind = 'video' if mime_type.startswith('video') else 'audio'
            path = os.path.join(folder, f"{name}.{kind}.{itag}")
            files.append(open(path, 'wb'))
            if paths.setdefault(kind, path) != path:
                return lambda chunk: None
            return files[-1].write

        try:
            stream = YouTube(url, client=CLIENTS[attempt % len(CLIENTS)]).streams.get_by_itag(itag)
            if stream is None:
                error = f"itag {itag} is not available"
                continue
            ClipServerAbrStream(stream=stream, write_chunk=None, monostate=stream._monostate,
                                start_ms=int(max(0, start - LEAD_SECONDS) * 1000),
                                end_ms=int(end * 1000), open_file=open_file).start()
        except Exception as e:
            error = e
            continue
        finally:
            for f in files:
                f.close()
        if 'video' in paths and 'audio' in paths:
            return paths['video'], paths['audio']
        error = 'the server did not send both audio and video'
    raise Exception(f"Could not download the clip from {start:g}s to {end:g}s: {error}")


def keyframe_before(path, time):
    import subprocess
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-skip_frame', 'nokey',
                          '-show_entries', 'frame=best_effort_timestamp_time', '-of', 'csv=p=0', path],
                         check=True, capture_output=True, text=True).stdout
    keyframes = [float(t) for t in out.split() if t.replace('.', '', 1).isdigit()]
    return max([t for t in keyframes if t <= time + 0.001], default=time)


def ffmpeg(*args):
    import subprocess
    subprocess.run(['ffmpeg', '-y', *args], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def download_range(url, itag, start, end, out_path):
    import os
    import shutil
    import tempfile
    folder = tempfile.mkdtemp(prefix='.sabr_', dir=os.path.dirname(out_path) or '.')
    try:
        # Block boundaries on round times, where YouTube segments (and
        # therefore keyframes) usually start
        bounds = [start]
        time = (int(start) // BLOCK_SECONDS + 1) * BLOCK_SECONDS
        while time < end:
            bounds.append(time)
            time += BLOCK_SECONDS
        bounds.append(end)

        blocks = []
        for i in range(len(bounds) - 1):
            print(f"  Downloading block {i + 1} of {len(bounds) - 1}...")
            blocks.append(download_block(url, itag, bounds[i], bounds[i + 1], folder, f"block{i}"))

        # Video is not re-encoded, so every block must start on a keyframe.
        # Audio is cut at the same times to keep both in sync.
        cuts = [keyframe_before(video, bounds[i]) for i, (video, _) in enumerate(blocks)] + [end]

        print('  Joining blocks...', end=' ')
        videos = open(os.path.join(folder, 'videos.txt'), 'w')
        audios = open(os.path.join(folder, 'audios.txt'), 'w')
        for i, (video, audio) in enumerate(blocks):
            if cuts[i] >= cuts[i + 1]:
                continue
            ffmpeg('-ss', f"{cuts[i]}", '-to', f"{cuts[i + 1]}", '-i', video,
                   '-map', '0:v:0', '-c', 'copy', f"{video}.mp4")
            # The audio has no index to seek in, so cut it after decoding
            ffmpeg('-copyts', '-i', audio, '-ss', f"{cuts[i]}", '-to', f"{cuts[i + 1]}",
                   '-map', '0:a:0', '-c:a', 'pcm_s16le', f"{audio}.wav")
            videos.write(f"file '{os.path.abspath(video)}.mp4'\n")
            audios.write(f"file '{os.path.abspath(audio)}.wav'\n")
        videos.close()
        audios.close()
        ffmpeg('-f', 'concat', '-safe', '0', '-i', videos.name,
               '-f', 'concat', '-safe', '0', '-i', audios.name,
               '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy', '-c:a', 'aac', '-b:a', '160k',
               '-movflags', '+faststart', '-shortest', out_path)
        print('done!')
    finally:
        shutil.rmtree(folder, ignore_errors=True)
